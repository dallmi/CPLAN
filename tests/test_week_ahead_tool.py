"""The agent's Week Ahead tool: filters in, the chat table out.

Runs on the coming-up sample through the same CSV the agent pack ships, so
what is tested here is what the agent reads.
"""

import copy
import json
from datetime import date
from pathlib import Path

import pytest

from pipeline.report import week_ahead_data
from pipeline.report import week_ahead_tool as tool

SAMPLE = json.loads((Path(__file__).resolve().parents[1] / "pipeline" / "dashboard"
                     / "coming-up.sample.json").read_text(encoding="utf-8"))
FRIDAY = date(2026, 11, 27)


@pytest.fixture
def pack(tmp_path):
    path = tmp_path / "10-week-ahead.csv"
    week_ahead_data.write_csv(SAMPLE, path)
    return tool.load(path)


@pytest.fixture
def pack_without_levels(tmp_path):
    data = copy.deepcopy(SAMPLE)
    data["levels_available"] = False
    for activity in data["activities"]:
        for person in activity["people"]:
            person["level"] = ""
    path = tmp_path / "w.csv"
    week_ahead_data.write_csv(data, path)
    return tool.load(path)


def _table_rows(text):
    return [line for line in text.splitlines() if line.startswith("| ")]


def test_unfiltered_focus_week_matches_the_page_tile(pack):
    t = tool.table(pack, today=FRIDAY)
    assert "**Week Ahead · Week 49 · Mon 30 Nov – Sun 6 Dec**" in t
    assert "Unfiltered: every GEB/GEB-1 activity in the horizon." in t
    assert "Data as of Fri 27 Nov 2026 · 14 activities, 1 event" in t
    # 13 single activities + 1 event row (1 GEB activity, 2 supporting), plus the header line
    assert len(_table_rows(t)) == 1 + 14
    assert _table_rows(t)[0] == "| Day | Executive | Activity | Type | Priority | Reach |"
    assert t.rstrip().endswith('Ask for "this as Excel" to get the full file with all 16 columns.')


def test_a_row_reads_as_on_the_page(pack):
    t = tool.table(pack, today=FRIDAY)
    assert ("| Mon 30 Nov | President Investment Bank · GEB | Global Markets outlook media briefing"
            " | External | P1 Share price sensitive | < 1000 |") in t
    assert "| Wed 2 Dec | Head APAC · GEB-1 | **Asia client forum 2026** (event, 1 activity) |" in t


def test_filters_combine_and_the_sentence_says_so(pack):
    t = tool.table(pack, today=FRIDAY, executive="Group CFO", priority=[1, 2])
    assert ("Filtered: executive Group CFO; P1, P2. "
            "Not every activity in the horizon is shown.") in t
    assert all("Group CFO" in row for row in _table_rows(t)[1:])


def test_a_loose_executive_name_fails_with_the_names(pack):
    with pytest.raises(ValueError, match="Group CFO"):
        tool.table(pack, today=FRIDAY, executive="CFO")


def test_the_executive_name_ignores_case(pack):
    assert "executive Group CFO" in tool.table(pack, today=FRIDAY, executive="group cfo")


def test_unknown_filter_fails_loudly(pack):
    with pytest.raises(TypeError, match="executive"):
        tool.table(pack, today=FRIDAY, exec="Group CFO")


def test_search_is_the_pages_token_and(pack):
    t = tool.table(pack, today=FRIDAY, search="Asia PRESS")
    assert "Asia client forum 2026" in t
    assert 'Filtered: search "Asia PRESS".' in t
    assert "Town hall" not in t


def test_a_filtered_event_counts_what_was_shown(pack):
    sel = tool.select(pack, today=FRIDAY, search="Asia client forum press release")
    parent = next(r for r in sel.rows if r.get("bold"))
    assert "filtered: 1 of 3 shown" in parent["cells"][12]
    assert parent["cells"][3] == "Head APAC"


def test_an_event_cut_by_a_filter_says_how_much_is_shown(pack):
    t = tool.table(pack, today=FRIDAY, period="all", executive="Group CFO")
    assert "(event, 1 of 5 activities shown)" in t


def test_a_midweek_question_still_shows_the_whole_week(pack):
    sel = tool.select(pack, today=date(2026, 12, 2))
    assert sel.horizon.start == date(2026, 11, 30)
    t = tool.table(pack, today=date(2026, 12, 2))
    assert "Week 49 · Mon 30 Nov – Sun 6 Dec" in t
    assert "Mon 30 Nov" in "".join(_table_rows(t)) and "Tue 1 Dec" in "".join(_table_rows(t))


def test_a_friday_question_drops_what_ended_and_moves_what_runs(pack):
    running = dict(pack.rows[0], start="2026-12-01", end="2026-12-09")
    ended = dict(pack.rows[0], start="2026-12-01", end="2026-12-04")
    pack.rows = [running, ended]
    placed = tool.select(pack, today=date(2026, 12, 4))
    assert placed.horizon.start == date(2026, 12, 7)
    assert [r["day"] for r in tool._placed(pack, placed.horizon)] == ["2026-12-07"]


def test_a_horizon_past_the_pack_names_the_missing_weeks(pack):
    t = tool.table(pack, today=date(2026, 12, 4), period="all")
    assert "Week 53 is not in this pack." in t
    assert "(export 7 days old)" in t
    assert "Week 53 ·" not in t


def test_no_member_list_means_no_levels(pack_without_levels):
    t = tool.table(pack_without_levels, today=FRIDAY)
    assert " · GEB" not in t
    with pytest.raises(ValueError, match="member list"):
        tool.table(pack_without_levels, today=FRIDAY, level=["GEB"])


def test_no_match_says_so(pack):
    t = tool.table(pack, today=FRIDAY, search="no such activity anywhere")
    assert "No activities match the current filters." in t
    assert "| Day |" not in t


def test_reach_and_extra_columns(pack):
    t = tool.table(pack, today=FRIDAY, type=["External"], reach_min="> 100k")
    assert "Filtered: External; reach from > 100k." in t
    assert all(row.endswith("| > 100k |") for row in _table_rows(t)[1:])
    with pytest.raises(ValueError, match="> 100k"):
        tool.table(pack, today=FRIDAY, reach_min="huge")


def test_all_weeks_come_one_table_per_week(pack):
    t = tool.table(pack, today=FRIDAY, period="all")
    assert "**Week Ahead · Weeks 49–52 · Mon 30 Nov – Sun 27 Dec**" in t
    for week in (49, 50, 51, 52):
        assert f"**Week {week} · " in t
    assert "· 31 activities, 4 events" in t


def test_load_finds_the_csv_beside_it(tmp_path, monkeypatch):
    week_ahead_data.write_csv(SAMPLE, tmp_path / "10-week-ahead.csv")
    monkeypatch.chdir(tmp_path)
    assert "Week 49" in tool.table(today=FRIDAY)


def test_load_says_where_it_looked(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(FileNotFoundError, match="/mnt/data"):
        tool.load()


def test_the_workbook_is_named_and_written_like_the_pages(pack, tmp_path):
    from openpyxl import load_workbook
    path = tool.workbook(pack, today=FRIDAY, period="all", out_dir=tmp_path)
    assert Path(path).name == "CPLAN_coming-up_2026-W49_to_2026-W52.xlsx"
    ws = load_workbook(path).active
    assert ws.title == "Coming up"
    assert ws["A1"].value == "Week Ahead · Weeks 49–52 · Mon 30 Nov – Sun 27 Dec"
    assert ws["A3"].value == ("Data as of Fri 27 Nov 2026 · generated Fri 27 Nov 2026, 07:00"
                              " · 31 activities, 4 events")
    assert ws.page_setup.orientation == "landscape"


def test_a_workbook_for_weeks_the_pack_does_not_hold_refuses(pack, tmp_path):
    with pytest.raises(ValueError, match="not in this pack"):
        tool.workbook(pack, today=date(2026, 12, 25), out_dir=tmp_path)


def test_an_event_found_only_through_a_supporting_activity_says_so(pack):
    t = tool.table(pack, today=FRIDAY, search="Asia PRESS")
    assert "0 of 1" not in t
    assert "(event, 1 supporting activity matches)" in t


def test_no_excel_offer_when_no_week_is_in_the_pack(pack):
    t = tool.table(pack, today=date(2026, 12, 25))
    assert "is not in this pack." in t
    assert "this as Excel" not in t
