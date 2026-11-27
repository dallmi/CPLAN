# Board Level and Executive Filter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The member list can mark people as BoD, so the Chairman is no longer filed as GEB-1 anywhere. The coming-up page gets a one-person executive filter by name.

**Architecture:** `membership` reads an optional `level` column. `data.build_scope` adds `executives_bod` when the list names a BoD member. Every consumer of the split (workbook, agent pack, page) picks up the third column only when it exists. The page adds a BoD chip, a `data-people` attribute and a dropdown filtered by its script.

**Tech Stack:** Python 3 (pandas, openpyxl), `template_engine`, vanilla JS in the frozen template, pytest, Playwright.

**Spec:** [`docs/superpowers/specs/2026-11-27-board-level-and-executive-filter-design.md`](../specs/2026-11-27-board-level-and-executive-filter-design.md)

Run tests with: `PYTHONPATH=. .venv/bin/python -m pytest <path> -v`

## Global Constraints

- Without a BoD entry in the list, the workbook, the agent pack and the page are byte-identical to before. The existing tests must pass unchanged; that is the proof.
- Level values: `BoD`, `GEB`, or empty (meaning GEB). Matching is case-insensitive and ignores surrounding spaces. Anything else raises `MembershipError` naming the file, row and value.
- The three split columns (`executives_bod`, `executives_geb`, `executives_geb1`) partition the combined `executives` field.
- BoD is ordered first wherever levels are listed.
- No real names in committed files. The example list and the samples use placeholders and roles.
- All constraints of the coming-up plans still hold: values escaped (`esc_attr` in attributes), `check.ps1` markers and version, no brand name.

## Review Focus

1. **A list with a `level` column but no BoD rows.** Everything must be identical to a list without the column. Test in Task 2.
2. **A name in two levels**, e.g. on the list twice with BoD and GEB. That is refused as ambiguous, naming both rows. Test in Task 1.
3. **An executive whose name contains a quote or `|`.** `data-people` and the option must stay inert, and filtering by that name must still work. Tests in Task 4.
4. **The dropdown combined with a chip that leaves the person no activities.** Rows are empty, the "No matching" text appears and the reset clears both. Browser test in Task 4.
5. **An XLSX list with the `level` column**, as well as CSV. Test in Task 1.

---

### Task 1: Level column in the member list

**Files:** Modify `pipeline/report/membership.py`, `geb-members.csv.example`. Test: `tests/test_report_membership.py`.

**Interfaces:** Produces:
- `BOARD = "BoD"`, `GEB = "GEB"`
- `Entry.level` (`"BoD"` | `"GEB"`)
- `Membership.level_of(name, email="") -> str | None`
- `Membership.has_board -> bool`
- `is_member` unchanged in behaviour

- [ ] **Step 1: Failing tests:**
  - `test_level_column_is_optional`
  - `test_empty_level_means_geb`
  - `test_bod_is_read_case_insensitively`
  - `test_an_unknown_level_is_refused_with_row_and_value`
  - `test_a_person_listed_at_two_levels_is_refused` *(Review Focus 2)*
  - `test_level_is_read_from_xlsx` *(Review Focus 5)*
  - `test_has_board`
  - `test_level_of_matches_by_email_or_name`
- [ ] **Step 2: Run** `pytest tests/test_report_membership.py`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** The readers return `(row, email, name, level)`; `level` is optional in the header.
- [ ] **Step 4: Run** again. Expected: PASS. The example list gains the `level` column with one `BoD` placeholder row.
- [ ] **Step 5: Commit**: `Let the member list mark the board of directors`

### Task 2: `executives_bod` in the scope and the workbook

**Files:** Modify `pipeline/report/config.py`, `pipeline/report/data.py`, `pipeline/scripts/report_calendar.py`, `pipeline/report/calendar_sheet.py`, `pipeline/report/table_sheets.py`, `pipeline/scripts/check_cardinality.py`. Tests: `tests/test_report_data.py`, `tests/test_report_calendar_script.py` (or the summary-sheet tests).

**Interfaces:** Produces:
- `config.EXECUTIVES_BOD = "executives_bod"`
- `FIELD_TITLES["executives_bod"] = "BoD"`
- `config.split_fields(membership) -> tuple`: `("executives_bod", "executives_geb", "executives_geb1")` when `membership.has_board`, else `EXECUTIVES_SPLIT`

- [ ] **Step 1: Failing tests:**
  - `test_bod_members_get_their_own_column_and_leave_geb1`
  - `test_the_three_split_columns_partition_the_field`
  - `test_no_bod_column_without_a_bod_entry` *(Review Focus 1)*
  - Workbook: `test_a_bod_entry_adds_a_bod_block_above_geb`
  - Workbook: `test_the_summary_gets_a_bod_row_only_with_a_bod_entry`
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** the column in `build_scope`, the swap through `split_fields`, the people and split field sets, the summary row and the cardinality fields.
- [ ] **Step 4: Run** the new tests plus every `tests/test_report_*.py` and `tests/test_check_cardinality.py`. Expected: PASS, with the pre-existing tests unchanged.
- [ ] **Step 5: Commit**: `Show the board of directors as its own level in the workbook`

### Task 3: Agent pack

**Files:** Modify `pipeline/report/agent_pack.py`, `pipeline/report/agent_builder.py`. Test: `tests/test_agent_pack.py`, `tests/test_agent_builder.py`.

- [ ] **Step 1: Failing tests:**
  - `test_activities_get_a_bod_column_only_with_a_bod_entry`
  - `test_bod_blocks_follow_the_geb_blocks`
  - `test_the_summary_names_bod_involvement`
  - `test_the_reading_guide_explains_bod` (pack and agent-builder texts mention `executives_bod` and "BoD")
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** The column goes before "GEB members". `executives_bod` joins the block maps and lists wherever `executives_geb` is, including `CALENDAR_SKIP_BLOCKS`. Add the summary line and the text.
- [ ] **Step 4: Run** `pytest tests/test_agent_pack.py tests/test_agent_builder.py tests/test_check_cardinality.py`. Expected: PASS.
- [ ] **Step 5: Commit**: `Carry the board level into the agent pack`

### Task 4: Page: BoD level and executive filter

**Files:** Modify `pipeline/report/coming_up.py`, `pipeline/report/coming_up_render.py`, `pipeline/dashboard/coming-up.template.html`, `pipeline/dashboard/coming-up.sample.json`, `pipeline/dashboard/coming-up.golden.html`. Tests: `tests/test_coming_up.py`, `tests/test_report_coming_up.py`, `tests/test_coming_up_browser.py`.

**Interfaces:** The data object gains:
- `levels`: e.g. `["BoD", "GEB", "GEB-1"]`, or `[]` without a list
- `executives`: `[{"name", "level", "count"}]`, ordered by level, then count descending, then name

Rows gain `data-people`. The template adds `[level_chip]` rows and `[exec_option]` rows.

- [ ] **Step 1: Sample.** Give "Year-end leadership video" a second person, `"Chairman"`, level `BoD`. Regenerate `levels` and `executives` in the sample.
- [ ] **Step 2: Failing tests:**
  - Data:
    - `test_bod_people_carry_the_bod_level`
    - `test_executives_are_ordered_by_level_then_count`
    - `test_levels_lists_bod_only_with_board_data`
  - Render:
    - `test_the_bod_chip_appears_only_with_board_data`
    - `test_the_executive_dropdown_lists_every_executive_with_counts`
    - `test_a_name_with_quotes_stays_inert` *(Review Focus 3)*
  - Browser:
    - `test_choosing_an_executive_filters_rows_events_and_tiles`
    - `test_reset_clears_the_executive`
    - `test_an_executive_and_a_chip_can_leave_nothing` *(Review Focus 4)*
- [ ] **Step 3: Run.** Expected: FAIL.
- [ ] **Step 4: Implement.** The script adds `state.person`; `passes` checks `data-people` split on `|`; the print line names the person.
- [ ] **Step 5: Regenerate the golden file**, run the three test files, then check visually in the browser.
- [ ] **Step 6: Commit**: `Filter the coming-up page by executive, and show the board level`

### Task 5: Manifest, docs, full suite

- [ ] **Step 1:** Update `check.ps1`: version, new markers for every changed listed file, and new entries for listed files that have none.
- [ ] **Step 2:** Update the README section on the member list (the `level` column) and the "Coming-up page" section (the executive filter).
- [ ] **Step 3: Run** the full suite, `report_dashboard.py --board coming-up --check` and the brand grep. Expected: all pass, `matches`, no hits.
- [ ] **Step 4: Commit**: `List the board-level files in the manifest and document the level column`
