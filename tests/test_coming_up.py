"""The coming-up page's horizon and data object, built from the report scope."""

from datetime import date, datetime

import pytest

from pipeline.report import coming_up
from pipeline.report.coming_up import build_data, coming_up_config, focus_window
from pipeline.report.config import ReportConfig
from tests import report_fixtures
from tests.report_fixtures import HIDE_HEADER, load_fixture_scope

GENERATED = datetime(2025, 3, 14, 7, 0)
FIXTURE_FRIDAY = date(2025, 3, 14)   # horizon 2025-03-17 .. 2025-04-13


def _scope(tmp_path, today=FIXTURE_FRIDAY, membership=None, with_packs=False):
    horizon = focus_window(today)
    scope = load_fixture_scope(tmp_path / "csv", coming_up_config(horizon), membership,
                               with_packs=with_packs)
    return scope, horizon


def _data(tmp_path, today=FIXTURE_FRIDAY):
    scope, horizon = _scope(tmp_path, today)
    return build_data(scope, horizon, GENERATED, today)


def _extra_rows(monkeypatch, *rows):
    monkeypatch.setattr(report_fixtures, "INTERNAL_ROWS",
                        report_fixtures.INTERNAL_ROWS + list(rows))


def _geb_row(sp_id, tracking_id, name, start, **overrides):
    overrides.setdefault("BOD*GEB", "<p>Example, Ada</p>")
    return report_fixtures._row(sp_id, tracking_id, name, start, **overrides)


@pytest.mark.parametrize("today, start, focus_end, end", [
    (date(2026, 11, 27), date(2026, 11, 30), date(2026, 12, 6), date(2026, 12, 27)),   # Fri
    (date(2026, 11, 30), date(2026, 11, 30), date(2026, 12, 6), date(2026, 12, 27)),   # Mon
    (date(2026, 12, 2), date(2026, 11, 30), date(2026, 12, 6), date(2026, 12, 27)),    # Wed
    (date(2026, 12, 3), date(2026, 11, 30), date(2026, 12, 6), date(2026, 12, 27)),    # Thu
    (date(2026, 12, 4), date(2026, 12, 7), date(2026, 12, 13), date(2027, 1, 3)),      # Fri
    (date(2026, 12, 5), date(2026, 12, 7), date(2026, 12, 13), date(2027, 1, 3)),      # Sat
])
def test_focus_window_follows_the_weekday(today, start, focus_end, end):
    horizon = focus_window(today)
    assert (horizon.start, horizon.focus_end, horizon.end) == (start, focus_end, end)
    assert len(horizon.weeks) == 4
    assert horizon.weeks[0].focus and not any(w.focus for w in horizon.weeks[1:])
    assert all(w.first_day == w.monday for w in horizon.weeks), "always whole weeks"
    assert horizon.weeks[0].first_day == start
    assert all(w.last_day.weekday() == 6 for w in horizon.weeks)


def test_focus_window_crosses_the_year():
    horizon = focus_window(date(2026, 12, 25))
    assert horizon.start == date(2026, 12, 28)
    assert horizon.weeks[0].iso_week == 53
    assert horizon.weeks[1].iso_week == 1
    assert horizon.end == date(2027, 1, 24)


def test_the_config_is_any_leadership_with_nothing_else_excluded():
    horizon = focus_window(FIXTURE_FRIDAY)
    config = coming_up_config(horizon)
    assert (config.date_from, config.date_to) == (horizon.start, horizon.end)
    # "any": build_data splits leadership from pack siblings itself.
    assert config.executives == "any"
    assert config.exclude_priorities == () and config.exclude_objectives == ()
    assert config.audience_bands is None and config.include_archived is True


def test_only_geb_activities_are_in_scope(tmp_path):
    titles = [a["title"] for a in _data(tmp_path)["activities"]]
    assert "With a GEB/GEB-1 person" in titles
    assert "With other senior executives" not in titles


def test_an_activity_started_earlier_is_placed_on_the_first_day(tmp_path, monkeypatch):
    _extra_rows(monkeypatch, _geb_row(90, "IC-0090", "Started last week", "2025-03-10",
                                      **{"End date": "2025-03-20"}))
    found = [a for a in _data(tmp_path)["activities"] if a["title"] == "Started last week"]
    assert len(found) == 1
    activity = found[0]
    assert activity["day"] == "2025-03-17"
    assert activity["since"] == "2025-03-10"
    assert activity["until"] == "2025-03-20"
    assert activity["week"] == 0


@pytest.mark.parametrize("end", ["", "2025-03-18"])
def test_missing_or_backwards_end_gives_no_until(tmp_path, monkeypatch, end):
    _extra_rows(monkeypatch, _geb_row(91, "IC-0091", "Odd end", "2025-03-20",
                                      **{"End date": end}))
    activity = next(a for a in _data(tmp_path)["activities"] if a["title"] == "Odd end")
    assert activity["day"] == "2025-03-20"
    assert activity["end"] == activity["start"] == "2025-03-20"
    assert activity["until"] == "" and activity["since"] == ""


def test_short_notice_boundary(tmp_path, monkeypatch):
    _extra_rows(monkeypatch, _geb_row(97, "IC-0097", "Second GEB row", "2025-03-25"))
    scope, horizon = _scope(tmp_path)
    frame = scope.frame.copy()
    geb = frame.index[frame["has_executives"]]
    assert len(geb) >= 2
    frame["lead_time_days"] = None
    frame.loc[geb[0], "lead_time_days"] = 6.0
    scope.frame = frame
    by_days = {a["lead_time_days"]: a["short_notice"]
               for a in build_data(scope, horizon, GENERATED, FIXTURE_FRIDAY)["activities"]}
    assert by_days[6] is True
    assert by_days[None] is False
    frame["lead_time_days"] = 7.0
    scope.frame = frame
    assert not any(a["short_notice"] for a in
                   build_data(scope, horizon, GENERATED, FIXTURE_FRIDAY)["activities"])


def test_without_a_member_list_no_level_is_guessed(tmp_path):
    data = _data(tmp_path)
    assert data["levels_available"] is False
    people = [p for a in data["activities"] for p in a["people"]]
    assert people and all(p["level"] == "" for p in people)
    assert {"name": "Ada Example", "level": ""} in people


def test_hidden_rows_are_counted(tmp_path, monkeypatch):
    _extra_rows(monkeypatch, _geb_row(92, "IC-0092", "Not for circulation", "2025-03-18",
                                      **{HIDE_HEADER: "TRUE"}))
    data = _data(tmp_path)
    assert data["hidden_excluded"] == 1
    assert "Not for circulation" not in [a["title"] for a in data["activities"]]


def test_only_hidden_leadership_activities_of_these_weeks_are_counted(tmp_path, monkeypatch):
    hide = {HIDE_HEADER: "TRUE"}
    nobody = {h: "" for h in _geb_row(0, "", "", "") if "GEB" in h}
    assert nobody
    _extra_rows(monkeypatch,
                _geb_row(92, "IC-0092", "Secret in the weeks", "2025-03-18", **hide),
                _geb_row(92, "IC-0092", "Secret in the weeks", "2025-03-18", **hide),
                _geb_row(94, "IC-0094", "Secret long past", "2024-01-10",
                         **{**hide, "End date": "2024-01-10"}),
                _geb_row(95, "IC-0095", "Secret, no executive", "2025-03-18", **{**hide, **nobody}))
    data = _data(tmp_path)
    assert data["hidden_excluded"] == 4
    assert data["hidden_executives"] == 1
    assert "Secret" not in str(data)


def test_an_empty_horizon_is_a_valid_object(tmp_path):
    data = _data(tmp_path, today=date(2030, 1, 4))
    assert data["activities"] == []
    assert len(data["weeks"]) == 4
    assert data["horizon"] == {"start": "2030-01-07", "focus_end": "2030-01-13",
                               "end": "2030-02-03"}


def test_missing_matches_the_frame(tmp_path, monkeypatch):
    _extra_rows(monkeypatch, _geb_row(93, "IC-0093", "Thin record", "2025-03-21",
                                      **{"Activity": "", "Lead Team": ""}))
    scope, horizon = _scope(tmp_path)
    by_id = dict(zip(scope.frame["tracking_id"], scope.frame["missing_fields"]))
    for activity in build_data(scope, horizon, GENERATED, FIXTURE_FRIDAY)["activities"]:
        assert activity["missing"] == list(by_id[activity["tracking_id"]])
    thin = next(a for a in build_data(scope, horizon, GENERATED, FIXTURE_FRIDAY)["activities"]
                if a["title"] == "Thin record")
    assert "activity_description" in thin["missing"] and thin["completeness"] < 100


def test_the_object_carries_its_dates_and_week_shape(tmp_path):
    data = _data(tmp_path)
    assert data["generated"] == "2025-03-14T07:00"
    assert data["export_date"] == "2025-03-14" and data["export_age_days"] == 0
    assert data["weeks"][0] == {"index": 0, "iso_week": 12, "first_day": "2025-03-17",
                                "last_day": "2025-03-23", "focus": True}
    activity = next(a for a in data["activities"] if a["title"] == "With a GEB/GEB-1 person")
    assert activity["type"] == "Internal"
    assert activity["priority"] == 2 and activity["priority_label"] == "label"
    assert activity["key"].startswith("a")


def test_activities_are_ordered_by_day_then_priority(tmp_path, monkeypatch):
    _extra_rows(monkeypatch,
                _geb_row(94, "IC-0094", "Same day, P3", "2025-03-19", Priority="3 - x"),
                _geb_row(95, "IC-0095", "Same day, P1", "2025-03-19", Priority="1 - x"),
                _geb_row(96, "IC-0096", "Later day", "2025-03-18", Priority="4 - x"))
    titles = [a["title"] for a in _data(tmp_path)["activities"]]
    assert titles.index("Later day") < titles.index("Same day, P1")
    assert titles.index("Same day, P1") < titles.index("With a GEB/GEB-1 person")
    assert titles.index("With a GEB/GEB-1 person") < titles.index("Same day, P3")



# --- events -------------------------------------------------------------------

def _pack_row(sp_id, tracking_id, name, start, pack, geb=True, **overrides):
    overrides.setdefault("Communication pack:C", pack)
    overrides.setdefault("Communication pack", f"Pack {pack}")
    if geb:
        return _geb_row(sp_id, tracking_id, name, start, **overrides)
    return report_fixtures._row(sp_id, tracking_id, name, start, **overrides)


def _by_title(data):
    return {a["title"]: a for a in data["activities"]}


def test_a_pack_with_two_geb_activities_is_an_event(tmp_path, monkeypatch):
    _extra_rows(monkeypatch, _pack_row(101, "IC-0101", "Ev A one", "2025-03-18", "CP-901"),
                _pack_row(102, "IC-0102", "Ev A two", "2025-03-19", "CP-901"))
    data = _data(tmp_path)
    acts = _by_title(data)
    key = acts["Ev A one"]["event"]
    assert key and key == acts["Ev A two"]["event"]
    event = data["events"][key]
    assert set(event["activity_keys"]) == {acts["Ev A one"]["key"], acts["Ev A two"]["key"]}
    assert (event["first_day"], event["last_day"]) == ("2025-03-18", "2025-03-19")
    assert not acts["Ev A one"]["support"]


def test_a_geb_and_a_non_geb_activity_make_an_event_with_one_supporting(tmp_path, monkeypatch):
    _extra_rows(monkeypatch, _pack_row(103, "IC-0103", "Ev B lead", "2025-03-18", "CP-902"),
                _pack_row(104, "IC-0104", "Ev B release", "2025-03-18", "CP-902", geb=False))
    acts = _by_title(_data(tmp_path))
    assert acts["Ev B release"]["support"] is True
    assert acts["Ev B release"]["event"] == acts["Ev B lead"]["event"] != ""
    assert acts["Ev B release"]["people"] == []


def test_a_pack_with_one_activity_is_not_an_event(tmp_path, monkeypatch):
    _extra_rows(monkeypatch, _pack_row(105, "IC-0105", "Lonely", "2025-03-18", "CP-903"))
    lonely = _by_title(_data(tmp_path))["Lonely"]
    assert lonely["event"] == "" and lonely["pack_key"] == "CP-903"


def test_a_pack_of_only_non_geb_activities_is_absent(tmp_path, monkeypatch):
    _extra_rows(monkeypatch,
                _pack_row(106, "IC-0106", "Quiet one", "2025-03-18", "CP-904", geb=False),
                _pack_row(107, "IC-0107", "Quiet two", "2025-03-19", "CP-904", geb=False))
    data = _data(tmp_path)
    assert "Quiet one" not in _by_title(data) and "Quiet two" not in _by_title(data)
    assert not any(e["title"] == "Pack CP-904" for e in data["events"].values())


def test_a_pack_over_the_cap_is_not_grouped_and_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(coming_up, "MAX_EVENT_ACTIVITIES", 2)
    _extra_rows(monkeypatch,
                _pack_row(108, "IC-0108", "Big one", "2025-03-18", "CP-905"),
                _pack_row(109, "IC-0109", "Big two", "2025-03-19", "CP-905"),
                _pack_row(110, "IC-0110", "Big support", "2025-03-19", "CP-905", geb=False))
    data = _data(tmp_path)
    acts = _by_title(data)
    assert acts["Big one"]["event"] == "" and acts["Big two"]["event"] == ""
    assert "Big support" not in acts
    assert ["Pack CP-905", 3] in data["coverage"]["packs_over_cap"]


def test_an_event_across_two_weeks_keeps_one_key(tmp_path, monkeypatch):
    _extra_rows(monkeypatch, _pack_row(111, "IC-0111", "Span one", "2025-03-21", "CP-906"),
                _pack_row(112, "IC-0112", "Span two", "2025-03-25", "CP-906", geb=False))
    acts = _by_title(_data(tmp_path))
    assert acts["Span one"]["event"] == acts["Span two"]["event"] != ""
    assert (acts["Span one"]["week"], acts["Span two"]["week"]) == (0, 1)


def test_geb_figures_do_not_move(tmp_path, monkeypatch):
    _extra_rows(monkeypatch, _pack_row(113, "IC-0113", "Ev C", "2025-03-18", "CP-907"),
                _pack_row(114, "IC-0114", "Ev C support", "2025-03-18", "CP-907", geb=False))
    horizon = focus_window(FIXTURE_FRIDAY)
    leadership_only = load_fixture_scope(
        tmp_path / "with", ReportConfig(date_from=horizon.start, date_to=horizon.end,
                                        executives="with"))
    expected = sorted(leadership_only.frame["activity_name"])
    data = _data(tmp_path)
    assert sorted(a["title"] for a in data["activities"] if not a["support"]) == expected
    assert data["coverage"]["geb_total"] == len(expected)


def test_a_hidden_supporting_activity_is_absent(tmp_path, monkeypatch):
    _extra_rows(monkeypatch, _pack_row(115, "IC-0115", "Ev D", "2025-03-18", "CP-908"),
                _pack_row(116, "IC-0116", "Ev D hidden", "2025-03-18", "CP-908", geb=False,
                          **{HIDE_HEADER: "TRUE"}),
                _pack_row(117, "IC-0117", "Ev D shown", "2025-03-19", "CP-908", geb=False))
    acts = _by_title(_data(tmp_path))
    assert "Ev D hidden" not in acts and acts["Ev D shown"]["support"]


def test_without_a_pack_list_events_take_the_activity_pack_name(tmp_path, monkeypatch):
    _extra_rows(monkeypatch, _pack_row(118, "IC-0118", "Ev E", "2025-03-18", "CP-909"),
                _pack_row(119, "IC-0119", "Ev E two", "2025-03-19", "CP-909"))
    data = _data(tmp_path)
    event = data["events"][_by_title(data)["Ev E"]["event"]]
    assert event["title"] == "Pack CP-909"
    assert event["lead"] == "" and event["description"] == ""


def _short_packs(monkeypatch, start="2025-03-10", end="2025-04-04"):
    """The fixture's pack list with CP-100 as a moment rather than a year-long pack."""
    rows = [dict(r) for r in report_fixtures.PACK_ROWS]
    for row in rows:
        if row["LTID"] == "CP-100":
            row["Start date/time"], row["End date/time"] = start, end
    monkeypatch.setattr(report_fixtures, "PACK_ROWS", rows)


def test_with_a_pack_list_events_carry_its_lead_and_brief(tmp_path, monkeypatch):
    _short_packs(monkeypatch)
    scope, horizon = _scope(tmp_path, with_packs=True)
    data = build_data(scope, horizon, GENERATED, FIXTURE_FRIDAY)
    event = next(e for e in data["events"].values() if e["title"] == "Pack one")
    assert event["lead"] == "Pack lead" and event["lead_team"] == "Team"
    assert event["description"] == "Synthetic pack description"


def test_coverage_counts_geb_activities_in_events(tmp_path, monkeypatch):
    _extra_rows(monkeypatch, _pack_row(120, "IC-0120", "Ev F", "2025-03-18", "CP-910"),
                _pack_row(121, "IC-0121", "Ev F two", "2025-03-18", "CP-910"))
    data = _data(tmp_path)
    in_events = sum(1 for a in data["activities"] if a["event"] and not a["support"])
    assert data["coverage"]["geb_in_events"] == in_events >= 2


def test_event_keys_are_safe_in_an_attribute(tmp_path, monkeypatch):
    _extra_rows(monkeypatch, _pack_row(122, "IC-0122", "Odd id", "2025-03-18", 'CP "9/1"'),
                _pack_row(123, "IC-0123", "Odd id two", "2025-03-18", 'CP "9/1"'))
    key = _by_title(_data(tmp_path))["Odd id"]["event"]
    assert key and all(c.isalnum() or c in "_-" for c in key)



def test_two_packs_that_sanitise_alike_stay_two_events(tmp_path, monkeypatch):
    _extra_rows(monkeypatch,
                _pack_row(130, "IC-0130", "Slash one", "2025-03-18", "CP/1"),
                _pack_row(131, "IC-0131", "Slash two", "2025-03-18", "CP/1"),
                _pack_row(132, "IC-0132", "Space one", "2025-03-19", "CP 1"),
                _pack_row(133, "IC-0133", "Space two", "2025-03-19", "CP 1"))
    data = _data(tmp_path)
    acts = _by_title(data)
    assert acts["Slash one"]["event"] != acts["Space one"]["event"]
    assert set(data["events"][acts["Slash one"]["event"]]["activity_keys"]) == {
        acts["Slash one"]["key"], acts["Slash two"]["key"]}


def test_a_pack_name_on_a_later_row_is_not_lost(tmp_path, monkeypatch):
    _extra_rows(monkeypatch,
                _pack_row(134, "IC-0134", "Named later one", "2025-03-18", "CP-920",
                          **{"Communication pack": ""}),
                _pack_row(135, "IC-0135", "Named later two", "2025-03-19", "CP-920",
                          **{"Communication pack": "The real name"}))
    data = _data(tmp_path)
    assert data["events"][_by_title(data)["Named later one"]["event"]]["title"] == "The real name"


def test_a_pack_name_on_an_earlier_row_is_not_lost(tmp_path, monkeypatch):
    _extra_rows(monkeypatch,
                _pack_row(140, "IC-0140", "Named first one", "2025-03-18", "CP-923",
                          **{"Communication pack": "The first name"}),
                _pack_row(141, "IC-0141", "Named first two", "2025-03-19", "CP-923",
                          **{"Communication pack": ""}))
    data = _data(tmp_path)
    assert data["events"][_by_title(data)["Named first one"]["event"]]["title"] == "The first name"


def test_an_activity_of_an_oversized_pack_says_how_big_it_is(tmp_path, monkeypatch):
    monkeypatch.setattr(coming_up, "MAX_EVENT_ACTIVITIES", 2)
    _extra_rows(monkeypatch,
                _pack_row(136, "IC-0136", "Huge one", "2025-03-18", "CP-921"),
                _pack_row(137, "IC-0137", "Huge two", "2025-03-19", "CP-921"),
                _pack_row(138, "IC-0138", "Huge three", "2025-03-19", "CP-921"))
    huge = _by_title(_data(tmp_path))["Huge one"]
    assert huge["event"] == "" and huge["pack_count"] == 3
    lonely_scope = _by_title(_data(tmp_path / "x"))
    assert all(a["pack_count"] >= 1 for a in lonely_scope.values() if a["pack_key"])


def test_coverage_counts_what_was_left_out(tmp_path, monkeypatch):
    _extra_rows(monkeypatch,
                _pack_row(139, "IC-0139", "Left out", "2025-03-18", "CP-922", geb=False))
    data = _data(tmp_path)
    assert "Left out" not in _by_title(data)
    assert data["coverage"]["left_out"] >= 1


# --- board level and the executive index -------------------------------------

def _listed(**levels):
    from pipeline.report.membership import Entry, Membership, normalise_name
    return Membership(entries=tuple(
        Entry(email="", name=normalise_name(n), level=lvl) for n, lvl in levels.items()))


def _data_with(tmp_path, membership):
    scope, horizon = _scope(tmp_path, membership=membership)
    return build_data(scope, horizon, GENERATED, FIXTURE_FRIDAY)


def test_bod_people_carry_the_bod_level(tmp_path):
    data = _data_with(tmp_path, _listed(**{"Example, Ada": "BoD"}))
    ada = next(a for a in data["activities"] if a["title"] == "With a GEB/GEB-1 person")
    assert ada["people"] == [{"name": "Ada Example", "level": "BoD"}]
    assert data["levels"] == ["BoD", "GEB", "GEB-1"]


def test_levels_lists_bod_only_with_board_data(tmp_path):
    assert _data_with(tmp_path / "a", _listed(**{"Example, Ada": "GEB"}))["levels"] == ["GEB", "GEB-1"]
    assert _data_with(tmp_path / "b", None)["levels"] == []


def test_executives_are_ordered_by_level_then_count(tmp_path, monkeypatch):
    _extra_rows(monkeypatch,
                _geb_row(150, "IC-0150", "Geb1 one", "2025-03-18", **{"BOD*GEB": "<p>Zed, Zoe</p>"}),
                _geb_row(151, "IC-0151", "Geb1 two", "2025-03-19", **{"BOD*GEB": "<p>Zed, Zoe</p>"}),
                _geb_row(152, "IC-0152", "Geb one", "2025-03-20", **{"BOD*GEB": "<p>Member, Max</p>"}),
                _geb_row(153, "IC-0153", "Board one", "2025-03-21", **{"BOD*GEB": "<p>Chair, Cara</p>"}))
    data = _data_with(tmp_path, _listed(**{"Chair, Cara": "BoD", "Member, Max": "GEB"}))
    names = [(e["name"], e["level"], e["count"]) for e in data["executives"]]
    assert names[0] == ("Cara Chair", "BoD", 1)
    assert names[1] == ("Max Member", "GEB", 1)
    geb1 = [n for n in names if n[1] == "GEB-1"]
    assert geb1[0] == ("Zoe Zed", "GEB-1", 2)
    assert [n[2] for n in geb1] == sorted((n[2] for n in geb1), reverse=True)


def test_without_a_list_executives_have_no_level(tmp_path):
    data = _data_with(tmp_path, None)
    assert data["executives"] and all(e["level"] == "" for e in data["executives"])



# --- series: packs running longer than eight weeks ----------------------------

def test_a_pack_spanning_more_than_eight_weeks_is_a_series_not_an_event(tmp_path):
    # The fixture's CP-100 runs from January to December.
    scope, horizon = _scope(tmp_path, with_packs=True)
    data = build_data(scope, horizon, GENERATED, FIXTURE_FRIDAY)
    ada = next(a for a in data["activities"] if a["title"] == "With a GEB/GEB-1 person")
    assert ada["event"] == "" and ada["series"] == "Pack one"
    assert not any(a["support"] for a in data["activities"] if a["pack_key"] == "CP-100")
    assert ["Pack one", 347] in data["coverage"]["series"]


@pytest.mark.parametrize("end, is_event", [("2025-03-07", True), ("2025-03-08", False)])
def test_eight_weeks_is_the_boundary(tmp_path, monkeypatch, end, is_event):
    _short_packs(monkeypatch, start="2025-01-10", end=end)   # 56 and 57 days
    scope, horizon = _scope(tmp_path, with_packs=True)
    data = build_data(scope, horizon, GENERATED, FIXTURE_FRIDAY)
    ada = next(a for a in data["activities"] if a["title"] == "With a GEB/GEB-1 person")
    assert bool(ada["event"]) is is_event
    assert (ada["series"] == "") is is_event


def test_a_pack_without_a_known_span_stays_an_event(tmp_path, monkeypatch):
    _extra_rows(monkeypatch, _pack_row(160, "IC-0160", "Undated one", "2025-03-18", "CP-930"),
                _pack_row(161, "IC-0161", "Undated two", "2025-03-19", "CP-930"))
    acts = _by_title(_data(tmp_path))          # no pack list: no dates at all
    assert acts["Undated one"]["event"] != "" and acts["Undated one"]["series"] == ""



def test_the_span_counts_calendar_days_across_the_clock_change(tmp_path, monkeypatch):
    # 1 March to 27 April is 57 calendar days, but only 56 x 24 hours: the
    # clocks go forward on the last Sunday of March.
    _short_packs(monkeypatch, start="2025-03-01", end="2025-04-27")
    scope, horizon = _scope(tmp_path, with_packs=True)
    data = build_data(scope, horizon, GENERATED, FIXTURE_FRIDAY)
    ada = next(a for a in data["activities"] if a["title"] == "With a GEB/GEB-1 person")
    assert ada["series"] == "Pack one"
    assert ["Pack one", 57] in data["coverage"]["series"]


def test_an_activity_names_its_pack_by_the_list_title(tmp_path):
    scope, horizon = _scope(tmp_path, with_packs=True)
    ada = next(a for a in build_data(scope, horizon, GENERATED, FIXTURE_FRIDAY)["activities"]
               if a["title"] == "With a GEB/GEB-1 person")
    assert ada["pack"] == "Pack one"


def test_events_without_a_known_span_are_listed(tmp_path, monkeypatch):
    _extra_rows(monkeypatch, _pack_row(162, "IC-0162", "Undated A", "2025-03-18", "CP-931"),
                _pack_row(163, "IC-0163", "Undated B", "2025-03-19", "CP-931"))
    data = _data(tmp_path)
    assert "Pack CP-931" in data["coverage"]["undated_events"]


def test_the_series_threshold_is_whole_weeks():
    assert coming_up.SERIES_AFTER_DAYS % 7 == 0


def test_a_pack_without_an_end_date_is_a_series(tmp_path, monkeypatch):
    _short_packs(monkeypatch, start="2025-03-01", end="")
    scope, horizon = _scope(tmp_path, with_packs=True)
    data = build_data(scope, horizon, GENERATED, FIXTURE_FRIDAY)
    ada = next(a for a in data["activities"] if a["title"] == "With a GEB/GEB-1 person")
    assert ada["series"] == "Pack one" and ada["event"] == ""
    assert ["Pack one", None] in data["coverage"]["series"]


def test_two_series_with_one_title_and_one_open_end_do_not_crash(tmp_path, monkeypatch):
    rows = [dict(r) for r in report_fixtures.PACK_ROWS]
    twin = dict(rows[0], **{"LTID": "CP-300", "Title": "Pack one", "End date/time": ""})
    monkeypatch.setattr(report_fixtures, "PACK_ROWS", rows + [twin])
    _extra_rows(monkeypatch, _pack_row(170, "IC-0170", "Twin", "2025-03-18", "CP-300"))
    scope, horizon = _scope(tmp_path, with_packs=True)
    series = build_data(scope, horizon, GENERATED, FIXTURE_FRIDAY)["coverage"]["series"]
    assert ["Pack one", None] in series and ["Pack one", 347] in series


def test_a_pack_with_no_dates_at_all_stays_an_event(tmp_path, monkeypatch):
    _short_packs(monkeypatch, start="", end="")
    scope, horizon = _scope(tmp_path, with_packs=True)
    data = build_data(scope, horizon, GENERATED, FIXTURE_FRIDAY)
    ada = next(a for a in data["activities"] if a["title"] == "With a GEB/GEB-1 person")
    assert ada["series"] == "" and ada["event"] != ""
    assert "Pack one" in data["coverage"]["undated_events"]


def _start_of(tmp_path, monkeypatch, start, zone="Europe/Zurich", **overrides):
    _extra_rows(monkeypatch, _geb_row(95, "IC-0095", "Timed", start,
                                      **{"Time zone": zone, **overrides}))
    return next(a for a in _data(tmp_path)["activities"] if a["title"] == "Timed")


def test_an_activity_carries_its_start_time_as_sharepoint_shows_it(tmp_path, monkeypatch):
    # The hour as entered, never converted, beside the zone chosen for it.
    activity = _start_of(tmp_path, monkeypatch, "20.03.2025 10:00",
                         zone="Eastern Standard Time (America) - GMT-5:00")
    assert activity["time"] == "10:00 New York time"


@pytest.mark.parametrize("zone, shown", [
    ("Near East Time - GMT+4:00", "08:00 Abu Dhabi time"),
    ("European Central Time - GMT+1:00", "08:00 Zurich time"),
    ("India Standard Time - GMT+5:30", "08:00 India time"),
    ("", "08:00"),                       # no zone chosen: none is claimed
    ("Some new zone - GMT+4:00", "08:00"),   # unmapped: no place to name
])
def test_the_chosen_zone_is_named_as_a_time(tmp_path, monkeypatch, zone, shown):
    assert _start_of(tmp_path, monkeypatch, "20.03.2025 08:00", zone=zone)["time"] == shown


def test_a_utc_value_is_shown_at_the_hour_the_form_shows(tmp_path, monkeypatch):
    # The export writes UTC; 14:45Z on 20 March is 15:45 in Zurich (CET).
    assert _start_of(tmp_path, monkeypatch, "2025-03-20T14:45:00Z",
                     **{"End date": "2025-03-20T15:45:00Z"})["time"] == "15:45 Zurich time"


def test_midnight_is_no_time_entered(tmp_path, monkeypatch):
    assert _start_of(tmp_path, monkeypatch, "2025-03-20")["time"] == ""
    assert _start_of(tmp_path, monkeypatch, "20.03.2025 00:00")["time"] == ""


def test_an_activity_started_earlier_shows_no_time(tmp_path, monkeypatch):
    # Its row sits on the first day of the page; a time there would read as
    # that day's start.
    activity = _start_of(tmp_path, monkeypatch, "10.03.2025 09:30",
                         **{"End date": "2025-03-20"})
    assert activity["since"] == "2025-03-10"
    assert activity["time"] == ""
