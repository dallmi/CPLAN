"""Tests for the date check.

It answers the questions the pipeline cannot answer about itself: in which
formats the source writes its dates, how many carry a time, and -- the one the
Week Ahead page depends on -- which clock the exported times are on.
"""

import csv
from pathlib import Path

import pytest

pytest.importorskip("pandas")

from pipeline.scripts import check_dates


HIDE_HEADER = "Hide_x0020_from_x0020_public_x0020_view"
HEADER = ["ID", "Title", "Start date", "End date", "Created", "Modified", "Time zone", "Channel",
          HIDE_HEADER]
NEW_YORK = "Eastern Standard Time (America) - GMT-5:00"
NAMES = {"internal": "InternalCommunicationActivities.csv",
         "external": "ExternalCommunicationActivities.csv"}


def _export(tmp_path: Path, rows, key="internal") -> Path:
    """Rows as (start, end, zone) or dicts; the rest is filled in."""
    path = tmp_path / NAMES[key]
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        for index, row in enumerate(rows, start=1):
            if not isinstance(row, dict):
                start, end, zone = row
                row = {"Start date": start, "End date": end, "Time zone": zone}
            writer.writerow([str(index), f"Activity {index}", row.get("Start date", ""),
                             row.get("End date", ""), row.get("Created", "01.03.2025 09:12"),
                             row.get("Modified", "02.03.2025 14:40"),
                             row.get("Time zone", "Europe/Zurich"),
                             row.get("Channel", "Email"),
                             row.get("hidden", "FALSE")])
    return path


def _collect(tmp_path):
    from pipeline.scripts.process_cplan import find_input_files
    return check_dates.collect(find_input_files(tmp_path))


def test_formats_are_counted_with_an_example(tmp_path):
    _export(tmp_path, [("20.03.2025 09:30", "", "Europe/Zurich"),
                       ("21.03.2025 10:00", "", "Europe/Zurich"),
                       ("2025-03-20T08:30:00Z", "", "Europe/Zurich")])
    start = _collect(tmp_path).fields["internal"]["start_date"]
    assert start.shapes["DD.MM.YYYY HH:MM"] == 2
    assert start.shapes["YYYY-MM-DDTHH:MM:SSZ (UTC)"] == 1
    assert start.examples["DD.MM.YYYY HH:MM"] == "20.03.2025 09:30"


def test_a_date_without_a_time_is_counted_as_date_only(tmp_path):
    _export(tmp_path, [("20.03.2025", "", "Europe/Zurich"),
                       ("20.03.2025 00:00", "", "Europe/Zurich"),
                       ("20.03.2025 09:30", "", "Europe/Zurich"),
                       ("", "", "Europe/Zurich")])
    start = _collect(tmp_path).fields["internal"]["start_date"]
    assert (start.rows, start.blank, start.date_only, start.timed) == (4, 1, 2, 1)


def test_an_unreadable_start_is_named_and_fails(tmp_path, capsys):
    _export(tmp_path, [("next Tuesday", "", "Europe/Zurich"),
                       ("20.03.2025 09:30", "", "Europe/Zurich")])
    assert check_dates.main(["--input", str(tmp_path)]) == 1
    assert "next Tuesday" in capsys.readouterr().out


def test_readable_dates_pass(tmp_path):
    _export(tmp_path, [("20.03.2025 09:30", "20.03.2025 10:30", "Europe/Zurich")])
    assert check_dates.main(["--input", str(tmp_path)]) == 0


def test_the_external_list_is_read_too(tmp_path, capsys):
    _export(tmp_path, [("20.03.2025 09:30", "", "Europe/Zurich")])
    _export(tmp_path, [("20.03.2025 11:00", "", "Europe/Zurich")] * 3, key="external")
    result = _collect(tmp_path)
    assert result.fields["external"]["start_date"].timed == 3
    check_dates.report(result)
    assert "External" in capsys.readouterr().out


def test_hidden_rows_are_left_out_and_counted(tmp_path):
    _export(tmp_path, [{"Start date": "20.03.2025 09:30", "hidden": "TRUE"},
                       ("20.03.2025 09:30", "", "Europe/Zurich")])
    result = _collect(tmp_path)
    assert result.fields["internal"]["start_date"].rows == 1
    assert result.hidden_excluded == 1


def test_an_end_before_its_start_is_counted(tmp_path):
    _export(tmp_path, [("20.03.2025 09:30", "19.03.2025 10:00", "Europe/Zurich"),
                       ("20.03.2025 09:30", "20.03.2025 10:00", "Europe/Zurich")])
    assert _collect(tmp_path).end_before_start["internal"] == 1


def _new_york_at(written_hours):
    return [(f"20.03.2025 {h:02d}:00", "", NEW_YORK) for h in written_hours]


def test_zurich_clock_times_read_as_the_page_reads_them(tmp_path, capsys):
    # Written 20:00-23:00: on a Zurich clock that is 15:00-18:00 in New York,
    # a working day there. Read as typed in New York, it would be the night.
    _export(tmp_path, _new_york_at([20, 21, 22, 23, 20, 21]))
    result = _collect(tmp_path)
    assert result.verdict() == "zurich"
    check_dates.report(result)
    assert "local times are right" in capsys.readouterr().out


def test_times_typed_in_local_time_are_flagged(tmp_path, capsys):
    # Written 09:00-14:00: a New York working day as typed; read on a Zurich
    # clock it would be 04:00-09:00 there.
    _export(tmp_path, _new_york_at([9, 10, 11, 12, 13, 14]))
    result = _collect(tmp_path)
    assert result.verdict() == "typed"
    check_dates.report(result)
    assert "as typed" in capsys.readouterr().out


def test_too_few_far_away_times_give_no_verdict(tmp_path):
    _export(tmp_path, _new_york_at([15]) + [("20.03.2025 09:30", "", "Europe/Zurich")] * 10)
    assert _collect(tmp_path).verdict() == "unclear"


def test_system_timestamps_are_counted_by_hour_as_written(tmp_path):
    _export(tmp_path, [{"Start date": "20.03.2025 09:30", "Modified": "02.03.2025 08:15"},
                       {"Start date": "20.03.2025 09:30", "Modified": "02.03.2025 08:50"}])
    assert _collect(tmp_path).hours["modified"][8] == 2


def test_no_export_fails(tmp_path):
    assert check_dates.main(["--input", str(tmp_path)]) == 1


def test_utc_values_are_read_as_typed_on_the_zurich_clock(tmp_path):
    # The export writes UTC. A planner who typed New York's 09:00 into a form
    # on the Zurich clock left 09:00 Zurich, which the export writes as
    # 08:00Z -- so "typed locally" is the Zurich time, not the UTC digits.
    _export(tmp_path, [(f"2025-03-20T{h:02d}:00:00Z", "", NEW_YORK) for h in (8, 9, 10, 11, 12, 13)])
    result = _collect(tmp_path)
    assert result.verdict() == "typed"
    assert result.zones["America/New_York"].zurich_hours[9] == 1


def test_far_away_starts_outside_the_working_day_are_listed_by_channel(tmp_path, capsys):
    # 10:00 Zurich is 05:00 in New York: an intranet post goes out then; a
    # town hall does not.
    _export(tmp_path, [{"Start date": "20.03.2025 10:00", "Time zone": NEW_YORK,
                        "Channel": "Intranet news article"}] * 3
                      + [{"Start date": "20.03.2025 10:00", "Time zone": NEW_YORK,
                          "Channel": "Town hall"}]
                      + [{"Start date": "20.03.2025 16:00", "Time zone": NEW_YORK,
                          "Channel": "Town hall"}])
    result = _collect(tmp_path)
    assert result.zones["America/New_York"].off_hours_channels == {
        "Intranet news article": 3, "Town hall": 1}
    check_dates.report(result)
    assert "Intranet news article (3)" in capsys.readouterr().out


def _entered(created, start, zone=NEW_YORK):
    return {"Start date": start, "Time zone": zone, "Created": created}


def test_periods_follow_the_entry_date_and_count_the_filled_zone(tmp_path):
    # Entered in Q1 without a zone, before the dropdown; in Q3 with New York,
    # typed locally (09:00-14:00 on the Zurich clock).
    _export(tmp_path, [_entered("10.02.2025 09:00", "20.03.2025 10:00", zone="")] * 4
                      + [_entered(f"10.08.2025 09:{m:02d}", f"20.09.2025 {h:02d}:00")
                         for m, h in enumerate((9, 10, 11, 12, 13, 14))])
    periods = _collect(tmp_path).periods
    assert (periods["2025-Q1"].rows, periods["2025-Q1"].with_zone) == (4, 0)
    q3 = periods["2025-Q3"]
    assert (q3.rows, q3.with_zone) == (6, 6)
    assert q3.west.rows == 6 and q3.west.lean() == "typed"
    assert q3.east.rows == 0


def test_since_keeps_only_activities_entered_from_that_day(tmp_path, capsys):
    _export(tmp_path, [_entered("10.02.2025 09:00", "20.03.2025 15:00")] * 3
                      + [_entered("10.08.2025 09:00", "20.09.2025 15:00")] * 2)
    from pipeline.scripts.process_cplan import find_input_files
    result = check_dates.collect(find_input_files(tmp_path), since=check_dates.parse_since("2025-06-01"))
    assert result.fields["internal"]["start_date"].rows == 2
    assert result.before_since == 3
    assert list(result.periods) == ["2025-Q3"]
    assert check_dates.main(["--input", str(tmp_path), "--since", "2025-06-01"]) == 0
    assert "entered from 2025-06-01" in capsys.readouterr().out


def test_a_since_that_is_not_a_date_is_refused(tmp_path):
    _export(tmp_path, [("20.03.2025 09:30", "", "Europe/Zurich")])
    with pytest.raises(SystemExit):
        check_dates.main(["--input", str(tmp_path), "--since", "June"])
