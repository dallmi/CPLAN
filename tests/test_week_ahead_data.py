"""The Week Ahead data as a CSV for the agent, in the page's export order."""

import csv
import json
from pathlib import Path

from pipeline.report import week_ahead_data

SAMPLE = json.loads((Path(__file__).resolve().parents[1] / "pipeline" / "dashboard"
                     / "coming-up.sample.json").read_text(encoding="utf-8"))


def test_rows_follow_the_page_export_order():
    out = week_ahead_data.rows(SAMPLE)
    focus = [r["title"] for r in out if r["week"] == 0]
    assert focus[:2] == ["Global Markets outlook media briefing",
                         "Year-end town hall: strategy update"]
    forum = [r for r in out if r["event_title"] == "Asia client forum 2026" and r["week"] == 0]
    assert [r["support"] for r in forum] == [0, 1, 1]
    assert [r["order"] for r in out] == list(range(len(out)))


def test_every_row_carries_the_pack_wide_facts():
    out = week_ahead_data.rows(SAMPLE)
    assert {r["export_date"] for r in out} == {"2026-11-27"}
    assert {r["generated"] for r in out} == {"2026-11-27T07:00"}
    assert {r["levels_available"] for r in out} == {1}


def test_the_rows_carry_every_column_and_nothing_else():
    for row in week_ahead_data.rows(SAMPLE):
        assert tuple(row) == week_ahead_data.COLUMNS


def test_written_csv_round_trips(tmp_path):
    n = week_ahead_data.write_csv(SAMPLE, tmp_path / "w.csv")
    with open(tmp_path / "w.csv", newline="", encoding="utf-8") as f:
        back = list(csv.DictReader(f))
    assert len(back) == n == len(week_ahead_data.rows(SAMPLE))
    assert tuple(back[0]) == week_ahead_data.COLUMNS
    assert json.loads(back[0]["people"])[0]["name"] == "President Investment Bank"


def test_an_empty_horizon_still_says_which_pack_it_is(tmp_path):
    empty = dict(SAMPLE, activities=[], events={})
    n = week_ahead_data.write_csv(empty, tmp_path / "w.csv")
    with open(tmp_path / "w.csv", newline="", encoding="utf-8") as f:
        back = list(csv.DictReader(f))
    assert n == 1 and back[0]["export_date"] == "2026-11-27" and back[0]["key"] == ""
