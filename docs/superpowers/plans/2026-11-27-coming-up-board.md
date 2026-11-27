# Coming-up Leadership Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the "Coming up" page — GEB/GEB-1 activities for the working week ahead plus three more weeks — as step 4 of the daily refresh and as a standalone launcher.

**Architecture:** The report's existing scope (`build_scope`) is reused with a leadership filter and a four-week window. A pure `build_data()` turns the scope into a plain dict, and a substitute-only renderer writes it through a frozen template. Rows are rendered on the server and the inline script only enhances them. `daily_refresh.py` calls the build as a never-fatal fourth step.

**Tech Stack:** Python 3 (pandas), the repo's `template_engine`, vanilla JS inside the frozen template, pytest, PowerShell 5.1 launchers.

**Spec:** [`docs/superpowers/specs/2026-11-27-coming-up-board-design.md`](../specs/2026-11-27-coming-up-board-design.md). The visual reference is [`docs/mockups/coming-up.html`](../../mockups/coming-up.html) v0.2.

Run tests with: `PYTHONPATH=. .venv/bin/python -m pytest <path> -v`

## Global Constraints

- The employer's brand name never appears in any file, identifier, test or commit. The commit hook (`core.hooksPath .githooks`) must be active.
- No real personal names in committed files. Sample and fixture data name executives by role ("Group CEO").
- No absolute paths in committed files.
- Every style literal lives in `pipeline/dashboard/coming-up.template.html`. Python renderers build strings, never tags (`template_engine` rule).
- Every value a template receives goes through `template_engine.esc()`. No raw-insert exception.
- Red (`#E60000` / `--primary`) only for P1 "share price sensitive" and the header bar. Amber only for short notice. Active chips are dark grey (`#404040`).
- The page makes no outside requests: no CDN, no web font, no `http` URL.
- The page is read correctly with JavaScript disabled: all four weeks are server-rendered, expanded.
- Focus week: the run date on Mon–Thu, the next Monday on Fri–Sun, always ending on a Sunday. The horizon is the focus week plus 3 calendar weeks.
- Scope: `executives="with"`, no priority or objective exclusions, archived included, hidden-from-public excluded and counted.
- Short notice: `lead_time_days < SHORT_NOTICE_DAYS` (7, from `pipeline/report/config.py`). A blank lead time is not short notice.
- Output: one fixed-name file, `CPLAN_coming-up.html`. It goes to `<OneDrive>/Projekte/CPLAN/Output/coming-up/` when `Projekte/CPLAN/Input` exists (created like `resolve_builder_output_dir` does), else to `pipeline/output/reports/`.
- The daily refresh step never changes the refresh's exit code.
- Launchers are pure ASCII and PowerShell 5.1-safe (no em dashes, no nested `""`).
- Every file listed in `check.ps1` that changes gets a new marker in the same commit, and `$manifestVersion` is bumped.

**Spec deviation, decided here:** the spec routes output through `resolve_output_dir()`, which writes into the OneDrive *Input* folder. A page meant to be shared belongs beside the agent-builder delivery in *Output*, so this plan follows `resolve_builder_output_dir`'s pattern instead. Task 4 updates the spec's Output bullet to match.

## Review Focus

1. **Markup in source text.** A title or description with `<`, `&` or `</div>` must show as text, and the page must stay intact. Test in Task 3.
2. **An empty horizon** (holiday weeks, or an export with nothing ahead). The page must still render: tiles at 0, each week saying "Nothing entered yet". Tests in Tasks 2 and 3.
3. **Other senior executives only.** An activity with an empty `bod_geb` but a filled "other executives" field must not appear. Test in Task 2.
4. **Bad dates.** With no end date, or an end before the start, the activity is placed at its start with no "until" label. Test in Task 2.
5. **Locked output file** (open in a sync client) during the refresh. The refresh still exits 0 and names the rerun command. Test in Task 5.

---

### Task 1: Record which completeness fields are blank

**Files:**
- Modify: `pipeline/report/data.py` (completeness block, around lines 316–327)
- Test: `tests/test_report_data.py`

**Interfaces:**
- Produces: `scope.frame["missing_fields"]`, a tuple of field names per row (empty tuple when complete). It is computed from exactly the per-type field lists that `completeness` uses.

- [ ] **Step 1: Write the failing tests** in `tests/test_report_data.py`:
  - `test_missing_fields_agree_with_completeness`: for every row of a fixture scope, `len(row.missing_fields) == 0` exactly when `row.completeness == 100`, and every listed name is in `scope.completeness_fields`.
  - `test_missing_fields_names_a_blank_description`: overwrite one fixture row's `Activity` with `""` via `_row(..., **{"Activity": ""})` in a local copy of the rows, build the scope, and assert `"activity_description" in row.missing_fields`.
- [ ] **Step 2: Run them** — `PYTHONPATH=. .venv/bin/python -m pytest tests/test_report_data.py -k missing_fields -v`. Expected: FAIL with `KeyError: 'missing_fields'`.
- [ ] **Step 3: Implement** `_missing(frame, fields) -> pd.Series` beside `_completeness` (blank test: `_is_blank`). Fill `frame["missing_fields"]` per type in the same `is_internal` split as `completeness`.
- [ ] **Step 4: Run** `PYTHONPATH=. .venv/bin/python -m pytest tests/test_report_data.py tests/test_agent_pack.py -v`. Expected: PASS. The pack must not start writing the column; `activity_rows` writes named columns only.
- [ ] **Step 5: Commit**: `git add pipeline/report/data.py tests/test_report_data.py && git commit -m "Name the blank fields behind each completeness score"`

---

### Task 2: Horizon and data object (`coming_up.py`)

**Files:**
- Create: `pipeline/report/coming_up.py`
- Test: `tests/test_coming_up.py`

**Interfaces:**
- Consumes: `Scope` (with `missing_fields` from Task 1), `ReportConfig`, `derive.priority_number`, `config.SHORT_NOTICE_DAYS`.
- Produces:
  - `@dataclass(frozen=True) class Horizon: start: date; focus_end: date; end: date; weeks: tuple[Week, ...]`. Also `@dataclass(frozen=True) class Week: index: int; monday: date; first_day: date; last_day: date; iso_week: int; focus: bool; partial: bool`.
  - `focus_window(today: date) -> Horizon`
  - `coming_up_config(horizon: Horizon) -> ReportConfig`, with `date_from=horizon.start`, `date_to=horizon.end`, `executives="with"`, all other filters off, `include_archived=True`.
  - `build_data(scope, horizon: Horizon, generated: datetime, export_date: date) -> dict`, in this shape (all strings ISO, the contract for Task 3):

```python
{
  "generated": "2026-11-27T07:12", "export_date": "2026-11-27", "export_age_days": 0,
  "horizon": {"start": "...", "focus_end": "...", "end": "..."},
  "weeks": [{"index": 0, "iso_week": 49, "first_day": "...", "last_day": "...", "focus": True, "partial": False}],
  "levels_available": True,          # False when scope.membership is None
  "hidden_excluded": 0,
  "activities": [{
    "key": "a0", "tracking_id": "", "title": "", "description": "",
    "day": "...",                    # placement day inside the horizon
    "start": "...", "end": "...",    # end == start when missing or earlier
    "since": "",                     # start date when start < horizon.start, else ""
    "until": "",                     # end date when end > day, else ""
    "week": 0,
    "people": [{"name": "", "level": "GEB" | "GEB-1" | ""}],
    "type": "Internal" | "External", "channel": "",
    "priority": 1 | None, "priority_label": "Share price sensitive",
    "band": "", "target_audience": "", "lead": "", "lead_team": "",
    "divisions": "", "region": "", "country": "", "campaign": "", "pack": "",
    "lead_time_days": 12 | None, "short_notice": False,
    "completeness": 100, "missing": [],
  }],
}
```

  `activities` are sorted by `day`, then priority (None last), then External before Internal, then band size descending (order from `config.AUDIENCE_BANDS`). `priority_label` is the source label after its `"<n> - "` prefix, or the raw label when there is no number. `people` come from `executives_geb` / `executives_geb1` when the membership list is present, else from `executives`, with level `""`.

Extra rows never go into `tests/report_fixtures.py`, because other tests pin `FIXTURE_ROW_COUNT`. A test that needs one does `monkeypatch.setattr(report_fixtures, "INTERNAL_ROWS", report_fixtures.INTERNAL_ROWS + [report_fixtures._row(...)])` before `load_fixture_scope`. That also applies to Task 1.

- [ ] **Step 1: Write the failing tests** in `tests/test_coming_up.py`:
  - `test_focus_window_follows_the_weekday` (parametrised). Fri 2026-11-27 → start 11-30, focus_end 12-06, end 12-27. Mon 11-30 → 11-30 / 12-06 / 12-27. Wed 12-02 → 12-02 / 12-06 / 12-27 with `weeks[0].partial is True`. Sat 12-05 → 12-07 / 12-13 / 01-03.
  - `test_focus_window_crosses_the_year`: Fri 2026-12-25 → start 12-28, `weeks[0].iso_week == 53`, `weeks[1].iso_week == 1`, end 2027-01-24.
  - `test_only_geb_activities_are_in_scope`: fixture scope with `coming_up_config(focus_window(date(2025, 3, 14)))`. IC-0007 ("With a GEB/GEB-1 person", 2025-03-19) is in. IC-0017 (other senior executives only) is not. *(Review Focus 3)*
  - `test_an_activity_started_earlier_is_placed_on_the_first_day`: a row starting 2025-03-10 and ending 2025-03-20 with `BOD*GEB` set → `day == "2025-03-17"`, `since == "2025-03-10"`, `until == "2025-03-20"`, and it appears exactly once.
  - `test_missing_or_backwards_end_gives_no_until`: end empty, and end before start → `until == ""`, `end == start`. *(Review Focus 4)*
  - `test_short_notice_boundary`: `lead_time_days` 6 → True, 7 → False, None → False. Set on a copy of the frame, the way `test_agent_pack.py` does.
  - `test_without_a_member_list_no_level_is_guessed`: `levels_available is False`, and every `people[*].level == ""`.
  - `test_hidden_rows_are_counted`: a fixture row with `HIDE_HEADER: "TRUE"` and GEB set → `hidden_excluded == 1`, and its title is absent.
  - `test_an_empty_horizon_is_a_valid_object`: `focus_window(date(2030, 1, 4))` → `activities == []`, 4 weeks. *(Review Focus 2)*
  - `test_missing_matches_the_frame`: every activity's `missing` equals its frame row's `missing_fields`.
- [ ] **Step 2: Run** `PYTHONPATH=. .venv/bin/python -m pytest tests/test_coming_up.py -v`. Expected: FAIL with `ModuleNotFoundError: pipeline.report.coming_up`.
- [ ] **Step 3: Implement** `Week`, `Horizon`, `focus_window`, `coming_up_config` and `build_data` in `pipeline/report/coming_up.py`. Placement uses `max(start, horizon.start)`, and the backwards-end rule is `ReportConfig.covers`'s. Executive names are split with `derive.split_people`.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit**: `git add pipeline/report/coming_up.py tests/test_coming_up.py && git commit -m "Derive the coming-up horizon and data object from the report scope"`

---

### Task 3: Frozen template, renderer, sample and golden board

**Files:**
- Create: `pipeline/dashboard/coming-up.template.html`, `pipeline/dashboard/coming-up.sample.json`, `pipeline/dashboard/coming-up.golden.html`, `pipeline/report/coming_up_render.py`
- Modify: `pipeline/scripts/report_dashboard.py` (`BOARDS`)
- Test: `tests/test_report_coming_up.py`

**Interfaces:**
- Consumes: the data dict from Task 2.
- Produces: `coming_up_render.validate(data: dict) -> list[str]`, `build_view(data: dict) -> dict`, `render(view: dict) -> str`, `TEMPLATE_PATH`, and the board key `"coming-up"` in `BOARDS` with `stem="CPLAN_coming-up"`.

Template rules:
- Markup and CSS come from the mockup v0.2.
- Row templates in the trailing `<!--ROWS -->` block: `[tile]`, `[strip_week]`, `[strip_day]`, `[week]`, `[day]`, `[row]`, `[top_item]`.
- Every `[row]` carries `data-key`, `data-type`, `data-pri`, `data-levels` (space-separated), `data-week` and `data-day`. The inline script filters on these attributes and on the row's `textContent`.
- The drawer detail is `<div id="board-data" hidden>{{ detail_json }}</div>`, read with `JSON.parse(el.textContent)`.
- All weeks render with class `open`. On load the script removes `open` from non-focus weeks, which keeps the no-JS page complete.
- A partial focus week's header reads "Week 49 · rest of this week".
- When `levels_available` is false, `{{ level_group }}` renders empty and the footer line names the missing split.
- With `export_age_days > 3`, the "Data as of" value carries the amber class and "(export N days old)".

- [ ] **Step 1: Write `coming-up.sample.json`.** Convert the mockup's 33 synthetic `RAW` rows into Task 2's dict shape (a one-off script in the scratchpad, not committed). Use `generated` "2026-11-27T07:00", `export_date` "2026-11-27", `hidden_excluded` 2, `levels_available` true, and roles as names. Add a `_comment` key.
- [ ] **Step 2: Write the failing tests** in `tests/test_report_coming_up.py`, modelled on `tests/test_report_leadership.py`:
  - `test_the_sample_reproduces_the_golden_board`
  - `test_rendering_twice_produces_the_same_bytes`
  - `test_check_mode_agrees_with_the_committed_golden`: `report_dashboard.main(["--board", "coming-up", "--check"]) == 0`
  - `test_the_board_leaves_no_placeholder_behind`
  - `test_every_activity_is_in_the_html_without_script`: strip `<script>…</script>`, then each sample title is present and the count of `class="row"` equals `len(activities)`.
  - `test_markup_in_source_text_stays_text`: a title of `"Q&A </div><b>x</b>"` renders as `Q&amp;A &lt;/div&gt;&lt;b&gt;x&lt;/b&gt;`, and the `board-data` element contains no raw `<`. *(Review Focus 1)*
  - `test_the_page_makes_no_outside_request`: no `http://` or `https://` in the page.
  - `test_every_colour_is_an_approved_token`: the same check as the leadership test, with the token set from the design system.
  - `test_red_marks_p1_only`: every element whose class list holds `p1` belongs to a row with `data-pri="1"`, and no `[row]` with another priority carries `p1`.
  - `test_an_empty_horizon_renders`: zero activities → 4 week sections, each containing "Nothing entered yet". *(Review Focus 2)*
  - `test_without_levels_there_is_no_level_filter`: `levels_available=False` → no `id="g-lvl"`.
  - `test_the_footer_names_hidden_rows`: the sample (`hidden_excluded` 2) → the footer contains "2 activities not for general circulation are excluded". With 0, the line is absent.
  - `test_validate_catches_an_activity_outside_its_week`: move one activity's `day` outside its week's bounds → `validate` returns a complaint naming its `key`.
  - `test_the_renderer_contains_no_markup`: the same check as the leadership test.
- [ ] **Step 3: Run** `PYTHONPATH=. .venv/bin/python -m pytest tests/test_report_coming_up.py -v`. Expected: FAIL (module missing).
- [ ] **Step 4: Implement** the template, `coming_up_render.py` and the `BOARDS` entry. `validate` checks: unique keys, `week` in range, `day` within that week's `first_day..last_day`, exactly one `focus` week. `build_view` computes the tiles (focus-week count, internal · external, P1, short notice), the strip heights (`max(6, round(58 * n / max))` px), the week summaries and the Top 3 (priority, then External first, then band), all escaped.
- [ ] **Step 5: Write the golden file** with `PYTHONPATH=. .venv/bin/python pipeline/scripts/report_dashboard.py --board coming-up --update-golden`. Open the golden file in a browser and compare it with the mockup: layout, search, drawer, print preview.
- [ ] **Step 6: Run** `PYTHONPATH=. .venv/bin/python -m pytest tests/test_report_coming_up.py tests/test_report_dashboard.py tests/test_report_leadership.py -v`. Expected: PASS.
- [ ] **Step 7: Commit**: `git add pipeline/dashboard/coming-up.* pipeline/report/coming_up_render.py pipeline/scripts/report_dashboard.py tests/test_report_coming_up.py && git commit -m "Freeze the coming-up board as a template with a golden file"`

---

### Task 4: Exports-to-page script, output folder, launcher

**Files:**
- Create: `pipeline/scripts/report_coming_up.py`, `comingup.cmd`, `comingup.ps1`
- Modify: `docs/superpowers/specs/2026-11-27-coming-up-board-design.md` (the Output bullet, see *Spec deviation*)
- Test: `tests/test_report_coming_up_script.py`

**Interfaces:**
- Consumes: `report_calendar.resolve_scope(args, config)`, `process_cplan.find_input_dir / find_input_files / find_onedrive_root / ONEDRIVE_INPUT_DIR / ONEDRIVE_OUTPUT_DIR`, and Tasks 2–3.
- Produces:
  - `@dataclass class BuildResult: path: Path; iso_week: int; focus_count: int; later_count: int`
  - `build(today: date | None = None, input_dir: Path | None = None, geb_members: Path | None = None, out: Path | None = None) -> BuildResult | None` (None when `resolve_scope` returned None, already logged)
  - `export_date_of(files: dict[str, Path]) -> date`: the newest file mtime, as a local date
  - `resolve_page_dir() -> Path`
  - `main(argv=None) -> int` with `--today YYYY-MM-DD`, `--input-dir`, `--geb-members`, `--out`. It exits 1 on None, so a standalone run fails loudly.
  - `OUTPUT_NAME = "CPLAN_coming-up.html"`

- [ ] **Step 1: Write the failing tests:**
  - `test_build_writes_the_fixed_name` (`tmp_path` fixture CSVs, `today=date(2025, 3, 14)`, `out=tmp_path / "out" / OUTPUT_NAME`): the file exists, and `result.iso_week == 12`.
  - `test_a_second_run_overwrites_the_same_file`: two builds → one file.
  - `test_the_page_agrees_with_the_agent_pack`: on the same fixture, `result.focus_count + result.later_count` equals the number of `agent_pack.activity_rows(scope_wide)` rows with `GEB/GEB-1 involved == "Yes"` whose start/end overlap the horizon via `ReportConfig(date_from=h.start, date_to=h.end).covers`.
  - `test_export_date_is_the_newest_file`: set two mtimes with `os.utime` and assert the later date.
  - `test_page_dir_is_created_only_beside_a_real_input_folder`: monkeypatch `find_onedrive_root` to `tmp_path`. Without `Projekte/CPLAN/Input` the result is the local fallback, and no `Output` dir is created. With it, `Projekte/CPLAN/Output/coming-up` exists.
  - `test_main_exits_nonzero_without_input`: an empty `--input-dir` → 1.
- [ ] **Step 2: Run** `PYTHONPATH=. .venv/bin/python -m pytest tests/test_report_coming_up_script.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `report_coming_up.py`. Pass `argparse.Namespace(input_dir=..., geb_members=...)` to `resolve_scope`. `generated = datetime.now()`. Log one line: `Wrote <path> (week <n>, <focus> + <later> activities)`.
- [ ] **Step 4: Write `comingup.ps1` / `comingup.cmd`** from `report.ps1` / `report.cmd`: the same `Resolve-CplanPython`, params `[string]$Today`, `[string]$InputDir`, `[string]$GebMembers`, `[switch]$NoOpen`. It opens the written file unless `-NoOpen`. Check with `grep -nP '[^\x00-\x7F]' comingup.ps1 comingup.cmd`: expected no output.
- [ ] **Step 5: Update the spec's Output bullet** to `Projekte/CPLAN/Output/coming-up/` and give the reason (a shared page belongs in Output, beside the agent-builder delivery).
- [ ] **Step 6: Run** `PYTHONPATH=. .venv/bin/python -m pytest tests/test_report_coming_up_script.py tests/test_coming_up.py -v`. Expected: PASS.
- [ ] **Step 7: Commit**: `git add pipeline/scripts/report_coming_up.py comingup.cmd comingup.ps1 tests/test_report_coming_up_script.py docs/superpowers/specs/2026-11-27-coming-up-board-design.md && git commit -m "Write the coming-up page from the exports, with its own launcher"`

---

### Task 5: Step 4 of the daily refresh

**Files:**
- Modify: `pipeline/scripts/daily_refresh.py`, `refresh.ps1`
- Test: `tests/test_daily_refresh.py`

**Interfaces:**
- Consumes: `report_coming_up.build`, `BuildResult`.
- Produces: `run_coming_up_step() -> bool`, and the `--skip-coming-up` flag. The banners become `Step n/4`.

- [ ] **Step 1: Write the failing tests:**
  - Extend `_stub_sync` to also stub `run_coming_up_step` (appending `"coming_up"`).
  - `test_main_runs_the_page_after_the_export`: call order ends `[..., "standalone", "coming_up"]`.
  - `test_skip_coming_up_leaves_the_page_out`
  - `test_the_page_runs_under_skip_pipeline`: `--skip-pipeline` still calls `"coming_up"`.
  - `test_a_failing_page_does_not_make_a_successful_refresh_look_failed`: monkeypatch `pipeline.scripts.report_coming_up.build` to raise `PermissionError("file is open in another program")`. `run_coming_up_step()` returns False and the output contains `Coming-up page skipped`, the error text and `python -m pipeline.scripts.report_coming_up`. *(Review Focus 5)*
  - `test_a_page_without_input_is_skipped_not_fatal`: `build` returns None → False, `Coming-up page skipped`.
- [ ] **Step 2: Run** `PYTHONPATH=. .venv/bin/python -m pytest tests/test_daily_refresh.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement** `run_coming_up_step` on the `run_standalone_step` pattern (broad `except`, a docstring giving the never-fatal reason), plus the flag and the renumbered banners. In `refresh.ps1`, add `[switch]$NoComingUp`, which appends `--skip-coming-up`, and a usage line.
- [ ] **Step 4: Run** `PYTHONPATH=. .venv/bin/python -m pytest tests/test_daily_refresh.py -v`. Expected: PASS.
- [ ] **Step 5: Commit**: `git add pipeline/scripts/daily_refresh.py refresh.ps1 tests/test_daily_refresh.py && git commit -m "Write the coming-up page as step 4 of the daily refresh"`

---

### Task 6: Manifest, docs and browser smoke test

**Files:**
- Modify: `check.ps1`, `docs/DAILY_ROUTINE.md` (step 4), `README.md` (refresh section and a short "Coming-up page" section)
- Create: `tests/test_coming_up_browser.py`

**Interfaces:**
- Consumes: everything above.

- [ ] **Step 1: Write `tests/test_coming_up_browser.py`.** Mark it with `pytest.importorskip("playwright.sync_api")`. It opens the golden file over a `file://` URL and checks:
  - typing `investor` in `#q` opens week 50 and leaves week 52 showing "No matching activities";
  - clicking a row opens `#drawer.on`, and `Escape` closes it;
  - dispatching `beforeprint` opens all weeks, and `afterprint` restores the previous state.
- [ ] **Step 2: Run** `PYTHONPATH=. .venv/bin/python -m pytest tests/test_coming_up_browser.py -v`. Expected: PASS, or SKIPPED where Playwright is absent.
- [ ] **Step 3: Update `check.ps1`.** Bump `$manifestVersion` to `"2026-11-27.1"` (the marker of its own entry too). Change the `daily_refresh.py` marker to `run_coming_up_step` and the `refresh.ps1` marker to `NoComingUp`. Add entries:
  - `pipeline\report\coming_up.py` (`def focus_window`)
  - `pipeline\report\coming_up_render.py` (`board-data`)
  - `pipeline\dashboard\coming-up.template.html` (`id="board-data"`)
  - `pipeline\scripts\report_coming_up.py` (`OUTPUT_NAME`)
  - `pipeline\report\data.py` (`missing_fields`)
  - `comingup.ps1` (`report_coming_up`)

  Each gets a one-line *Why*.
- [ ] **Step 4: Update the docs.** In `docs/DAILY_ROUTINE.md` step 4, say that the refresh also writes `CPLAN_coming-up.html` to `Projekte/CPLAN/Output/coming-up/`, and that `-NoComingUp` skips it. Put the same in the README's refresh section, plus a "Coming-up page" section with `comingup.cmd -Today`.
- [ ] **Step 5: Run the full suite and the guards:**
  - `PYTHONPATH=. .venv/bin/python -m pytest -q` → all pass.
  - `PYTHONPATH=. .venv/bin/python pipeline/scripts/report_dashboard.py --board coming-up --check` → `matches coming-up.golden.html`.
  - The brand grep from `Arbeit/CLAUDE.md` over `git grep` and `git log` → no hits.
- [ ] **Step 6: Commit and push**: `git add check.ps1 docs/DAILY_ROUTINE.md README.md tests/test_coming_up_browser.py && git commit -m "List the coming-up files in the manifest and document the fourth refresh step" && git push`
- [ ] **Step 7: Hand over to the corp machine.** List every changed file with its raw URL (`https://raw.githubusercontent.com/dallmi/CPLAN/main/<path>`) and its manifest marker.
