"""report_coming_up.py: exports in, the fixed-name page out."""

import os
import re
from datetime import date, datetime
from pathlib import Path

import pytest

from pipeline.report import agent_pack
from pipeline.report.coming_up import focus_window
from pipeline.report.config import ReportConfig
from pipeline.scripts import report_coming_up
from pipeline.scripts.report_coming_up import OUTPUT_NAME, build, export_date_of, main
from tests.report_fixtures import load_fixture_scope, write_activity_csvs

FRIDAY = date(2025, 3, 14)


@pytest.fixture
def csv_dir(tmp_path):
    directory = tmp_path / "csv"
    write_activity_csvs(directory)
    return directory


@pytest.fixture(autouse=True)
def no_member_list(monkeypatch):
    # The repository root may hold a real, gitignored member list on a work
    # machine; these tests must not depend on whether it is there.
    monkeypatch.setattr("pipeline.report.membership.default_path", lambda directory: None)


def test_build_writes_the_fixed_name(csv_dir, tmp_path):
    out = tmp_path / "out" / OUTPUT_NAME
    result = build(today=FRIDAY, input_dir=csv_dir, out=out)
    assert result.path == out and out.exists()
    assert result.iso_week == 12
    assert "Coming up" in out.read_text(encoding="utf-8")


def test_a_second_run_overwrites_the_same_file(csv_dir, tmp_path):
    out_dir = tmp_path / "out"
    build(today=FRIDAY, input_dir=csv_dir, out=out_dir / OUTPUT_NAME)
    build(today=FRIDAY, input_dir=csv_dir, out=out_dir / OUTPUT_NAME)
    assert [p.name for p in out_dir.iterdir()] == [OUTPUT_NAME]


def test_the_page_agrees_with_the_agent_pack(csv_dir, tmp_path):
    result = build(today=FRIDAY, input_dir=csv_dir, out=tmp_path / OUTPUT_NAME)
    horizon = focus_window(FRIDAY)
    window = ReportConfig(date_from=horizon.start, date_to=horizon.end)
    wide = agent_pack.pack_config(ReportConfig())
    scope = load_fixture_scope(tmp_path / "pack", wide)
    headers, rows = agent_pack.activity_rows(scope)
    column = {name: i for i, name in enumerate(headers)}
    expected = 0
    for row in rows:
        if row[column["GEB/GEB-1 involved"]] != "Yes" or not row[column["Start"]]:
            continue
        start = date.fromisoformat(row[column["Start"]])
        end = date.fromisoformat(row[column["End"]]) if row[column["End"]] else None
        expected += window.covers(start, end)
    assert expected > 0
    assert result.focus_count + result.later_count == expected


def test_export_date_is_the_newest_file(tmp_path):
    older, newer = tmp_path / "a.csv", tmp_path / "b.csv"
    older.write_text("x"), newer.write_text("x")
    os.utime(older, (datetime(2026, 11, 20, 9).timestamp(),) * 2)
    os.utime(newer, (datetime(2026, 11, 26, 9).timestamp(),) * 2)
    assert export_date_of({"internal": older, "external": newer}) == date(2026, 11, 26)


def test_page_dir_is_created_only_beside_a_real_input_folder(tmp_path, monkeypatch):
    from pipeline.scripts import process_cplan

    local = tmp_path / "checkout-output"
    monkeypatch.delenv(process_cplan.OUTPUT_ROOT_ENV, raising=False)
    monkeypatch.setattr(process_cplan, "find_onedrive_root", lambda: tmp_path)
    monkeypatch.setattr(process_cplan, "OUTPUT_DIR", local)
    assert report_coming_up.resolve_page_dir() == local / report_coming_up.PAGE_DIRNAME
    assert not (tmp_path / "Projekte" / "CPLAN" / "Output").exists()
    (tmp_path / "Projekte" / "CPLAN" / "Input").mkdir(parents=True)
    target = report_coming_up.resolve_page_dir()
    assert target == tmp_path / "Projekte" / "CPLAN" / "Output" / "coming-up"
    assert target.is_dir()


def test_main_exits_nonzero_without_input(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert main(["--input-dir", str(empty), "--out", str(tmp_path / OUTPUT_NAME)]) == 1


def test_main_reads_today_from_the_command_line(csv_dir, tmp_path, capsys):
    out = tmp_path / OUTPUT_NAME
    assert main(["--input-dir", str(csv_dir), "--out", str(out), "--today", "2025-03-14"]) == 0
    assert "week 12" in capsys.readouterr().out
    assert out.exists()


def test_the_launcher_is_plain_ascii():
    root = Path(__file__).resolve().parents[1]
    for name in ("comingup.cmd", "comingup.ps1"):
        text = (root / name).read_bytes()
        assert all(byte < 128 for byte in text), name


def test_the_log_line_says_when_the_split_is_missing(csv_dir, tmp_path, capsys):
    build(today=FRIDAY, input_dir=csv_dir, out=tmp_path / OUTPUT_NAME)
    line = [l for l in capsys.readouterr().out.splitlines() if "Wrote" in l][-1]
    assert "without the GEB/GEB-1 split (no member list)" in line


def test_export_date_ignores_files_that_are_not_activity_exports(tmp_path):
    activities, packs = tmp_path / "a.csv", tmp_path / "p.csv"
    activities.write_text("x"), packs.write_text("x")
    os.utime(activities, (datetime(2026, 11, 20, 9).timestamp(),) * 2)
    os.utime(packs, (datetime(2026, 11, 26, 9).timestamp(),) * 2)
    assert export_date_of({"internal": activities, "packs": packs}) == date(2026, 11, 20)


def test_the_launcher_reads_python_output_as_utf8():
    """Python writes a pipe in the ANSI code page on Windows unless told
    otherwise, and the input-file table it prints is box-drawing characters."""
    text = (Path(__file__).resolve().parents[1] / "comingup.ps1").read_text(encoding="ascii")
    call = text.index("& $python @args")
    assert 0 <= text.find('$env:PYTHONIOENCODING = "utf-8"') < call
    assert 0 <= text.find("[Console]::OutputEncoding = [System.Text.Encoding]::UTF8") < call


def test_both_launcher_files_are_in_the_manifest():
    text = (Path(__file__).resolve().parents[1] / "check.ps1").read_text(encoding="utf-8")
    assert 'Path = "comingup.cmd"' in text and 'Path = "comingup.ps1"' in text


def test_the_input_files_are_listed_once_per_run(csv_dir, tmp_path, monkeypatch):
    def second_lookup(*args, **kwargs):
        raise AssertionError("build() looked the input files up a second time")

    monkeypatch.setattr(report_coming_up, "find_input_files", second_lookup, raising=False)
    assert build(today=FRIDAY, input_dir=csv_dir, out=tmp_path / OUTPUT_NAME) is not None



def test_the_log_line_reports_events_and_coverage(csv_dir, tmp_path, capsys):
    result = build(today=FRIDAY, input_dir=csv_dir, out=tmp_path / OUTPUT_NAME)
    line = [l for l in capsys.readouterr().out.splitlines() if "Wrote" in l][-1]
    assert result.events >= 1
    assert f"{result.geb_in_events} in {result.events} event" in line


def test_an_oversized_pack_is_named_in_the_log(csv_dir, tmp_path, capsys, monkeypatch):
    from pipeline.report import coming_up
    monkeypatch.setattr(coming_up, "MAX_EVENT_ACTIVITIES", 1)
    build(today=FRIDAY, input_dir=csv_dir, out=tmp_path / OUTPUT_NAME)
    out = capsys.readouterr().out
    assert "pack not grouped (" in out and "cap 1): Pack one" in out



def test_the_log_says_how_many_activities_were_left_out(csv_dir, tmp_path, capsys):
    build(today=FRIDAY, input_dir=csv_dir, out=tmp_path / OUTPUT_NAME)
    out = capsys.readouterr().out
    assert re.search(r"\d+ activit(y|ies) without GEB/GEB-1 outside any event left out", out)



def test_the_log_names_series_packs(tmp_path, capsys):
    from tests.report_fixtures import write_pack_csv
    write_activity_csvs(tmp_path / "csv")
    write_pack_csv(tmp_path / "csv")
    build(today=FRIDAY, input_dir=tmp_path / "csv", out=tmp_path / OUTPUT_NAME)
    out = capsys.readouterr().out
    assert "series, not grouped (pack runs 347 days): Pack one" in out



def test_the_log_names_events_without_a_known_span(csv_dir, tmp_path, capsys):
    build(today=FRIDAY, input_dir=csv_dir, out=tmp_path / OUTPUT_NAME)
    out = capsys.readouterr().out
    # No pack list here: the fixture's one event has no dates to measure.
    assert "event without a known pack span: Pack one" in out


def test_the_log_names_a_series_without_an_end_date(tmp_path, capsys, monkeypatch):
    from tests import report_fixtures
    rows = [dict(r) for r in report_fixtures.PACK_ROWS]
    for row in rows:
        row["End date/time"] = ""
    monkeypatch.setattr(report_fixtures, "PACK_ROWS", rows)
    write_activity_csvs(tmp_path / "csv")
    report_fixtures.write_pack_csv(tmp_path / "csv")
    build(today=FRIDAY, input_dir=tmp_path / "csv", out=tmp_path / OUTPUT_NAME)
    assert "series, not grouped (pack has no end date): Pack one" in capsys.readouterr().out


def test_page_data_is_what_the_page_is_built_from(csv_dir):
    data = report_coming_up.page_data(today=FRIDAY, input_dir=csv_dir)
    assert data["horizon"]["start"] == "2025-03-17"
    assert data["generated"].startswith("2025-03-14T")
    assert data["activities"], "the fixture exports hold leadership activities"
    assert not data["levels_available"]


def test_page_data_is_none_without_usable_exports(tmp_path):
    assert report_coming_up.page_data(today=FRIDAY, input_dir=tmp_path) is None


def test_the_page_goes_under_a_named_output_folder(tmp_path, monkeypatch):
    """`--out-dir` and `CPLAN_OUT_DIR` move the page with every other delivery,
    into its own subfolder; a named folder that is not there is an error."""
    from pipeline.scripts import process_cplan

    monkeypatch.delenv(process_cplan.OUTPUT_ROOT_ENV, raising=False)
    assert report_coming_up.resolve_page_dir(str(tmp_path)) == tmp_path / "coming-up"
    monkeypatch.setenv(process_cplan.OUTPUT_ROOT_ENV, str(tmp_path))
    assert report_coming_up.resolve_page_dir() == tmp_path / "coming-up"
    with pytest.raises(process_cplan.OutputRootError):
        report_coming_up.resolve_page_dir(str(tmp_path / "typo"))


def test_the_page_is_week_ahead_in_the_dashboard_folder(csv_dir, tmp_path, monkeypatch, capsys):
    """The page is WeekAhead.html in the dashboard folder, and a copy left under
    the old name is named in the log -- nobody refreshes it any more."""
    from pipeline.scripts import synced_folders

    dashboard = tmp_path / "dashboard"
    dashboard.mkdir()
    (dashboard / "CPLAN_coming-up.html").write_text("old")
    monkeypatch.setenv(synced_folders.DASHBOARD_DIR_ENV, str(dashboard))
    result = build(today=FRIDAY, input_dir=csv_dir)
    assert OUTPUT_NAME == "WeekAhead.html"
    assert result.path == dashboard / "WeekAhead.html" and result.path.exists()
    out = capsys.readouterr().out
    assert f"An older copy is still at {dashboard / 'CPLAN_coming-up.html'}" in out
    assert (dashboard / "CPLAN_coming-up.html").read_text() == "old"


def test_a_named_dashboard_folder_that_is_missing_fails_cleanly(csv_dir, tmp_path):
    assert main(["--input-dir", str(csv_dir), "--dashboard-dir", str(tmp_path / "typo")]) == 1
    assert not (tmp_path / "typo").exists()
