"""The coming-up board: frozen template, substitute-only renderer, golden file."""

import copy
import json
import re
from pathlib import Path

import pytest

import pipeline.scripts.report_dashboard as report_dashboard
from pipeline.report import coming_up_render
from pipeline.report.coming_up_render import build_view, render, validate

REPO_ROOT = Path(__file__).resolve().parents[1]
SAMPLE = REPO_ROOT / "pipeline" / "dashboard" / "coming-up.sample.json"
GOLDEN = REPO_ROOT / "pipeline" / "dashboard" / "coming-up.golden.html"

# The design system's tokens (Arbeit/00-design-system), lower-cased.
APPROVED_PALETTE = {
    "#ffffff", "#000000", "#e60000", "#cccabc", "#b8b3a2", "#8e8d83", "#7a7870",
    "#5a5d5c", "#404040", "#bd000c", "#946f29", "#ecebe4", "#f5f0e1", "#f8f7f2",
    "#e4a911", "#fdf6e3", "#fbe6e7", "#0c7ec6",
}
HEX = re.compile(r"#[0-9a-fA-F]{6}\b")
SCRIPT = re.compile(r"<script>.*?</script>", re.DOTALL)
BOARD_DATA = re.compile(r'<div id="board-data" hidden>(.*?)</div>', re.DOTALL)


@pytest.fixture
def data():
    return report_dashboard.load_data(SAMPLE)


def _render(data):
    return render(build_view(data))


def _rows(page):
    """Each server-rendered activity row, as its own chunk of markup."""
    return re.findall(r'<button class="row[ "].*?</button>', page, re.DOTALL)


def test_the_sample_reproduces_the_golden_board(data):
    assert _render(data) == GOLDEN.read_text(encoding="utf-8"), (
        "The rendered board no longer matches the golden file. If the change "
        "was intended, run `python pipeline/scripts/report_dashboard.py "
        "--board coming-up --update-golden` and commit the result."
    )


def test_rendering_twice_produces_the_same_bytes(data):
    assert _render(data) == _render(data)


def test_check_mode_agrees_with_the_committed_golden(capsys):
    assert report_dashboard.main(["--board", "coming-up", "--check"]) == 0
    assert "matches" in capsys.readouterr().out


def test_the_board_leaves_no_placeholder_behind(data):
    assert "{{" not in _render(data)


def test_the_sample_is_valid(data):
    assert validate(data) == []


def test_every_activity_is_in_the_html_without_script(data):
    static = SCRIPT.sub("", _render(data))
    assert len(_rows(static)) == len(data["activities"])
    for activity in data["activities"]:
        assert coming_up_render.esc(activity["title"]) in static


def test_markup_in_source_text_stays_text(data):
    hostile = copy.deepcopy(data)
    hostile["activities"][0]["title"] = "Q&A </div><b>x</b>"
    hostile["activities"][0]["description"] = "</div><script>alert(1)</script>"
    page = _render(hostile)
    assert "Q&amp;A &lt;/div&gt;&lt;b&gt;x&lt;/b&gt;" in page
    assert "<script>alert" not in page
    payload = BOARD_DATA.search(page).group(1)
    assert "<" not in payload
    import html
    assert json.loads(html.unescape(payload))["activities"]["a0"]["title"] == "Q&A </div><b>x</b>"


def test_the_page_makes_no_outside_request(data):
    # The inlined xlsx writer names XML namespaces (http://schemas...): those
    # are identifiers inside the files it writes, not requests. A request is a
    # URL the browser would load or the script would fetch.
    page = _render(data)
    assert not re.search(r"""(src|href)\s*=\s*["']?https?:""", page)
    assert not re.search(r"""url\(\s*["']?https?:""", page)
    assert "fetch(" not in page and "XMLHttpRequest" not in page and "import(" not in page


def test_every_colour_is_an_approved_token(data):
    found = {m.group(0).lower() for m in HEX.finditer(_render(data))}
    assert found <= APPROVED_PALETTE, f"off-palette: {sorted(found - APPROVED_PALETTE)}"


def test_red_marks_p1_only(data):
    rows = _rows(_render(data))
    assert rows
    for row in rows:
        assert ("col-pri p1" in row) == ('data-pri="1"' in row), row[:200]


def test_an_empty_horizon_renders(data):
    empty = copy.deepcopy(data)
    empty["activities"] = []
    empty["events"] = {}
    empty["coverage"] = {"geb_total": 0, "geb_in_events": 0, "packs_over_cap": []}
    page = _render(empty)
    weeks = re.findall(r'<section class="week.*?</section>', page, re.DOTALL)
    assert len(weeks) == 4
    assert all("Nothing entered yet" in week for week in weeks)
    assert validate(empty) == []


def test_without_levels_there_is_no_level_filter(data):
    flat = copy.deepcopy(data)
    flat["levels_available"] = False
    for activity in flat["activities"]:
        for person in activity["people"]:
            person["level"] = ""
    page = _render(flat)
    assert 'id="src-lvl"' not in page
    assert "GEB and GEB-1 cannot be told apart" in page
    assert 'id="src-lvl"' in _render(data)


def test_the_page_says_how_many_leadership_activities_are_not_public(data):
    assert ("<dt>Non-public</dt><dd>1 GEB/GEB-1 activity in these weeks is excluded "
            "due to confidentiality.</dd>") in _render(data)
    several = copy.deepcopy(data)
    several["hidden_executives"] = 3
    assert "3 GEB/GEB-1 activities in these weeks are excluded" in _render(several)


def test_without_a_leadership_count_the_remark_is_general(data):
    general = copy.deepcopy(data)
    general["hidden_executives"] = 0
    page = _render(general)
    assert "<dd>Non-public activities are excluded due to confidentiality.</dd>" in page
    general["hidden_excluded"] = 0
    assert "<dt>Non-public</dt>" not in _render(general)


def test_not_visible_here_goes_when_nothing_is_left_out(data):
    clean = copy.deepcopy(data)
    clean["hidden_executives"] = clean["hidden_excluded"] = 0
    assert "<section hidden>" not in _render(clean)
    for activity in clean["activities"]:
        activity["completeness"] = 100
    assert "<section hidden>\n      <h3>Not visible here</h3>" in _render(clean)


def test_a_stale_export_is_flagged(data):
    stale = copy.deepcopy(data)
    stale["export_age_days"] = 5
    page = _render(stale)
    assert "export 5 days old" in page
    assert "export 0 days old" not in _render(data)


def test_the_focus_week_is_named_this_week_from_its_monday(data):
    assert '<span class="tag">Next week</span>' in _render(data)
    midweek = copy.deepcopy(data)
    midweek["generated"] = "2026-12-02T07:00"
    page = _render(midweek)
    assert '<span class="tag">This week</span>' in page
    assert "Activities this week" in page
    assert "Mon 30 Nov – Sun 6 Dec" in page


@pytest.mark.parametrize("generated, phrase, other", [
    ("2026-11-27T07:00", "next week", "this week"), ("2026-12-02T07:00", "this week", "next week")])
def test_every_label_names_the_week_the_page_shows(data, generated, phrase, other):
    dated = copy.deepcopy(data)
    dated["generated"] = generated
    page = _render(dated)
    assert f"Calendar<span>Who is on when, {phrase}</span>" in page
    assert f'<th scope="col">After {phrase}<small>' in page
    assert f'title="{phrase.capitalize()} on one A4 landscape page' in page
    assert f"Who is on when, {other}" not in page and f">After {other}<" not in page


def test_validate_catches_an_activity_outside_its_week(data):
    broken = copy.deepcopy(data)
    broken["activities"][0]["day"] = broken["weeks"][2]["first_day"]
    complaints = validate(broken)
    assert any("a0" in c for c in complaints)


def test_validate_catches_two_focus_weeks(data):
    broken = copy.deepcopy(data)
    broken["weeks"][1]["focus"] = True
    assert validate(broken)


def test_the_renderer_contains_no_markup():
    source = Path(coming_up_render.__file__).read_text(encoding="utf-8")
    assert "<div" not in source and "<span" not in source and "style=" not in source


def test_attribute_values_cannot_break_out_of_their_quotes(data):
    hostile = copy.deepcopy(data)
    target = next(a for a in hostile["activities"] if a["completeness"] < 100)
    target["missing"] = ['x" onmouseover="alert(1)']
    target["type"] = 'External" data-evil="1'
    page = _render(hostile)
    assert 'onmouseover="alert' not in page
    assert ' data-evil="1"' not in page, "a quote in the value became a new attribute"
    assert 'data-type="External&quot; data-evil=&quot;1"' in page
    assert "x&quot; onmouseover=&quot;alert(1)" in page


def test_the_short_notice_threshold_comes_from_the_config(data, monkeypatch):
    template = coming_up_render.TEMPLATE_PATH.read_text(encoding="utf-8")
    assert "7 days" not in template, "the threshold is SHORT_NOTICE_DAYS, not a literal"
    monkeypatch.setattr(coming_up_render, "SHORT_NOTICE_DAYS", 5)
    page = _render(data)
    assert "entered less than 5 days ahead" in page
    assert "<dt>Short notice</dt><dd>Entered less than 5 days before its date.</dd>" in page


def test_the_script_takes_its_lookup_tables_from_python(data):
    template = coming_up_render.TEMPLATE_PATH.read_text(encoding="utf-8")
    assert "var FIELD_LABEL = {" not in template and "var BAND_RANK = {" not in template
    import html
    meta = json.loads(html.unescape(
        re.search(r'<div id="board-meta" hidden>(.*?)</div>', _render(data), re.DOTALL).group(1)))
    assert meta["band_rank"] == coming_up_render.BAND_RANK
    assert meta["field_labels"] == coming_up_render.FIELD_LABELS


def test_band_rank_follows_the_configured_bands():
    from pipeline.report.config import AUDIENCE_BANDS
    assert list(coming_up_render.BAND_RANK) == list(AUDIENCE_BANDS)
    assert list(coming_up_render.BAND_RANK.values()) == list(range(1, len(AUDIENCE_BANDS) + 1))



# --- events -------------------------------------------------------------------

EVENT = re.compile(r'<div class="event[^"]*" data-event="(\w+)" data-week="(\d)">.*?</div></div>', re.DOTALL)


def _events(page):
    return [(m.group(1), int(m.group(2)), m.group(0)) for m in EVENT.finditer(page)]


def test_events_render_open_with_children_without_script(data):
    static = SCRIPT.sub("", _render(data))
    events = _events(static)
    assert [(key, week) for key, week, _ in events] == [
        ("eACF", 0), ("eINV", 1), ("eYE", 2), ("eYE", 3)]
    assert all('class="event open"' in chunk for _, _, chunk in events)
    investor_day = next(chunk for key, _, chunk in events if key == "eINV")
    assert len(_rows(investor_day)) == 8


def test_a_supporting_activity_never_renders_outside_an_event(data):
    page = SCRIPT.sub("", _render(data))
    inside = sum(len([r for r in _rows(chunk) if 'data-support="1"' in r])
                 for _, _, chunk in _events(page))
    everywhere = len([r for r in _rows(page) if 'data-support="1"' in r])
    assert inside == everywhere == sum(1 for a in data["activities"] if a["support"])


def test_continued_appears_from_the_second_week_on(data):
    events = {(key, week): chunk for key, week, chunk in _events(_render(data))}
    assert "continued from week 51" in events[("eYE", 3)]
    assert "continued" not in events[("eYE", 2)]
    assert "continued" not in events[("eINV", 1)]


def test_figures_exclude_supporting_activities(data):
    page = _render(data)
    leaders = [a for a in data["activities"] if not a["support"]]
    focus = [a for a in leaders if a["week"] == 0]
    assert f'<div class="tile-value" data-tile="count">{len(focus)}</div>' in page
    internal = sum(1 for a in focus if a["type"] == "Internal")
    assert f'<span data-tile="internal">{internal}</span>' in page
    week50 = [a for a in leaders if a["week"] == 1]
    assert f"{len(week50)} activities · " in page
    assert "· 1 pack" in page


def test_the_event_drawer_data_is_in_board_data(data):
    import html
    payload = json.loads(html.unescape(BOARD_DATA.search(_render(data)).group(1)))
    assert sorted(payload["events"]) == ["eACF", "eINV", "eYE"]
    assert payload["events"]["eINV"]["title"] == "Investor Day 2026"
    assert "a0" in payload["activities"]


def test_an_event_title_with_markup_stays_text(data):
    hostile = copy.deepcopy(data)
    hostile["events"]["eINV"]["title"] = "Day <b>&</b>"
    page = _render(hostile)
    assert "Day &lt;b&gt;&amp;&lt;/b&gt;" in page and "Day <b>&</b>" not in page


def test_the_page_says_pack_and_never_event(data):
    """`event` is the data's word; a reader meets one word, the source's own."""
    page = re.sub(r"<!--.*?-->|<style>.*?</style>", "", SCRIPT.sub("", BOARD_DATA.sub("", _render(data))),
                  flags=re.DOTALL)
    shown = re.sub(r"<[^>]+>", " ", page) + " ".join(
        re.findall(r'(?:title|aria-label)="([^"]*)"', page))
    titles = [a["title"] for a in data["activities"]] + [e["title"] for e in data["events"].values()]
    # "Event" is also a channel in the source, which is why the group is not
    # called that: a channel name is content and stays.
    channels = {a["channel"] for a in data["activities"] if a["channel"]}
    for text in sorted(titles, key=len, reverse=True) + [f"{c} ·" for c in channels]:
        shown = shown.replace(text, "")
    assert "Pack ·" in shown and "Pack details" in shown
    assert not re.search(r"\bevents?\b", shown, re.IGNORECASE)
    assert "Sprinklr" not in page


def test_the_pack_term_says_how_many_activities_are_grouped(data):
    assert ("<dt>Pack</dt><dd>9 of the 31 GEB/GEB-1 activities on this page are grouped into packs, "
            "each shown as one row.</dd>") in _render(data)
    alone = copy.deepcopy(data)
    for activity in alone["activities"]:
        if not activity["support"]:
            activity["event"] = ""
    assert "<dt>Pack</dt><dd>Activities that belong together, shown as one row.</dd>" in _render(alone)


def test_validate_catches_a_supporting_activity_without_an_event(data):
    broken = copy.deepcopy(data)
    support = next(a for a in broken["activities"] if a["support"])
    support["event"] = ""
    assert any(support["key"] in c for c in validate(broken))


def test_validate_catches_an_unknown_event(data):
    broken = copy.deepcopy(data)
    broken["activities"][0]["event"] = "eNOPE"
    assert any("eNOPE" in c for c in validate(broken))



def _drop(data, keys):
    out = copy.deepcopy(data)
    out["activities"] = [a for a in out["activities"] if a["key"] not in keys]
    for event in out["events"].values():
        event["activity_keys"] = [k for k in event["activity_keys"] if k not in keys]
    return out


def test_a_day_with_only_event_children_points_to_its_event(data):
    thursday = "2026-12-03"
    singles = {a["key"] for a in data["activities"] if a["day"] == thursday and not a["event"]}
    page = _render(_drop(data, singles))
    day = re.search(r'<div class="day" id="day-2026-12-03">.*?</div></div>', page, re.DOTALL)
    assert day, "the day keeps its anchor for the strip"
    assert "Nothing entered" not in day.group(0)
    assert "Asia client forum 2026" in day.group(0) and "Wed 2" in day.group(0)


def test_every_strip_day_with_activities_has_an_anchor(data):
    page = _render(data)
    for day in {a["day"] for a in data["activities"] if not a["support"]}:
        assert f'id="day-{day}"' in page, day


def test_continued_names_the_week_the_event_was_last_shown(data):
    moved = copy.deepcopy(data)
    # Year-end's leadership moves out of week 51 into week 49, leaving week 51
    # with its supporting activity only: week 52 continues from week 49.
    for a in moved["activities"]:
        if a["event"] == "eYE" and not a["support"] and a["week"] == 2:
            a["day"] = a["start"] = a["end"] = moved["weeks"][0]["first_day"]
            a["week"] = 0
    events = {(k, w): c for k, w, c in _events(_render(moved))}
    assert ("eYE", 2) not in events
    assert "continued from week 49" in events[("eYE", 3)]


def test_a_week_with_only_supporting_activities_shows_no_event(data):
    keys = {a["key"] for a in data["activities"] if a["week"] == 3 and not a["support"]}
    page = SCRIPT.sub("", _render(_drop(data, keys)))
    week = re.search(r'<section class="week[^"]*" data-week="3"[^>]*>.*?</section>', page, re.DOTALL).group(0)
    assert 'class="event' not in week
    assert "Nothing entered yet" in week


def test_the_terms_describe_supporting_activities(data):
    page = _render(data)
    assert "<dt>Supporting</dt><dd>An activity without GEB/GEB-1 that belongs to a pack. Shown there, but not counted.</dd>" in page
    assert "Filter: an executive of GEB or GEB-1 level is recorded on the activity;" not in page


def test_the_event_details_control_is_its_own_button(data):
    for _, _, chunk in _events(SCRIPT.sub("", _render(data))):
        assert '<button class="ev-open"' in chunk
        head = re.search(r'<button class="event-head".*?</button>', chunk, re.DOTALL).group(0)
        assert "ev-open" not in head


# --- board level and executive filter -----------------------------------------

def _levels(page):
    return re.findall(r'<span data-value="([^"]*)">', re.search(r'<div id="src-lvl" hidden>(.*?)</div>', page).group(1))


def test_the_bod_level_appears_only_with_board_data(data):
    assert "BoD" in _levels(_render(data))
    plain = copy.deepcopy(data)
    plain["levels"] = ["GEB", "GEB-1"]
    assert _levels(_render(plain)) == ["GEB", "GEB-1"]


def test_the_executive_filter_lists_every_executive_with_counts(data):
    # The page builds the Executive list from this hidden source, in its order.
    page = _render(data)
    source = re.search(r'<div id="src-person" hidden>(.*?)</div>', page).group(0)
    options = re.findall(r'<span data-value="([^"]*)">([^<]*)</span>', source)
    assert options[0] == ("Chairman", "Chairman · BoD (1)")
    assert options[1] == ("Group CEO", "Group CEO · GEB (7)")
    assert len(options) == len(data["executives"])


def test_rows_carry_their_people(data):
    import html
    page = _render(data)
    row = next(r for r in _rows(page) if "Year-end leadership video" in r)
    people = json.loads(html.unescape(re.search(r'data-people="([^"]*)"', row).group(1)))
    assert people == ["Chairman", "Group CEO"]


def test_a_name_with_quotes_stays_inert(data):
    import html
    odd = 'Quote "Q" <i>x</i> | Bar'
    hostile = copy.deepcopy(data)
    hostile["activities"][0]["people"] = [{"name": odd, "level": "GEB"}]
    hostile["executives"] = [{"name": odd, "level": "GEB", "count": 1}] + hostile["executives"]
    page = _render(hostile)
    assert "<i>x</i>" not in page
    attr = re.search(r'data-key="a0"[^>]*data-people="([^"]*)"', page).group(1)
    assert json.loads(html.unescape(attr)) == [odd]
    assert f'<span data-value="{html.escape(odd, quote=True)}">' in page


def test_without_levels_the_dropdown_shows_names_only(data):
    plain = copy.deepcopy(data)
    plain["levels_available"], plain["levels"] = False, []
    for e in plain["executives"]:
        e["level"] = ""
    page = _render(plain)
    assert '<span data-value="Group CEO">Group CEO (7)</span>' in page


def test_no_filter_is_a_form_control_the_browser_could_restore(data):
    # The filters are checkboxes the page builds itself and the export period
    # is a menu: a reload cannot bring back a choice the page does not show.
    page = _render(data)
    assert "<select" not in page
    assert '<input id="q" type="search"' in page and 'autocomplete="off"' in page



def test_an_event_is_shown_only_in_weeks_with_leadership(data):
    import html
    moved = copy.deepcopy(data)
    # The forum's LinkedIn highlights move to week 51, where the forum has no
    # leadership activity: that week must not show the event.
    post = next(a for a in moved["activities"] if a["event"] == "eACF" and a["support"]
                and "highlights" in a["title"])
    post["day"] = post["start"] = post["end"] = moved["weeks"][2]["first_day"]
    post["week"] = 2
    page = _render(moved)
    weeks = {(k, w) for k, w, _ in _events(page)}
    assert ("eACF", 0) in weeks and ("eACF", 2) not in weeks
    assert f'data-key="{post["key"]}"' not in SCRIPT.sub("", page)
    payload = json.loads(html.unescape(BOARD_DATA.search(page).group(1)))
    assert post["key"] in payload["events"]["eACF"]["activity_keys"]


def test_a_series_activity_carries_a_series_tag(data):
    tagged = copy.deepcopy(data)
    letter = next(a for a in tagged["activities"] if a["title"] == "Client letter: market outlook")
    letter["series"] = "Client letter series 2026"
    row = next(r for r in _rows(_render(tagged)) if "Client letter: market outlook" in r)
    assert "Series: Client letter series 2026" in row


def test_the_footer_defines_series_with_the_threshold(data):
    page = _render(data)
    assert "<dt>Series</dt><dd>A pack running more than 8 weeks.</dd>" in page



def test_packs_that_are_not_grouped_are_left_to_the_refresh_log(data):
    tagged = copy.deepcopy(data)
    tagged["coverage"]["series"] = [["Client letter series 2026", 347]]
    tagged["coverage"]["packs_over_cap"] = [["Annual results", 31]]
    page = _render(tagged)
    assert "Not grouped:" not in page and "<dt>Too large</dt>" not in page
    assert page.count("<dt>Series</dt>") == 1


def test_the_drawer_data_carries_the_series(data):
    import html
    tagged = copy.deepcopy(data)
    letter = next(a for a in tagged["activities"] if a["title"] == "Client letter: market outlook")
    letter["series"] = "Client letter series 2026"
    payload = json.loads(html.unescape(BOARD_DATA.search(_render(tagged)).group(1)))
    assert payload["activities"][letter["key"]]["series"] == "Client letter series 2026"



def test_the_xlsx_writer_is_inlined_byte_for_byte(data):
    from pipeline.report.coming_up_render import XLSX_WRITER_PATH
    code = XLSX_WRITER_PATH.read_text(encoding="utf-8")
    assert code in _render(data)
    assert "</script" not in code.lower()


# --- who is involved, at a glance ---------------------------------------------

def test_the_column_says_who_is_involved(data):
    page = _render(data)
    assert "<span>GEB / GEB-1 involved</span>" in page
    assert "<span>Who</span>" not in page


def test_every_person_carries_their_own_level(data):
    mixed = copy.deepcopy(data)
    town_hall = next(a for a in mixed["activities"] if a["title"].startswith("Year-end town hall"))
    town_hall["people"] = [{"name": "Group CEO", "level": "GEB"}, {"name": "Head APAC", "level": "GEB-1"}]
    row = next(r for r in _rows(_render(mixed)) if "Year-end town hall" in r)
    assert '<span class="person">Group CEO<span class="lvl">GEB</span></span>' in row
    assert '<span class="person">Head APAC<span class="lvl">GEB-1</span></span>' in row


def test_an_event_row_names_every_executive(data):
    events = {(k, w): c for k, w, c in _events(_render(data))}
    head = re.search(r'<button class="event-head".*?</button>', events[("eINV", 1)], re.DOTALL).group(0)
    for name in ("Group CEO", "Group CFO", "President Global Wealth Management",
                 "President Investment Bank"):
        assert f'<span class="person">{name}<span class="lvl">GEB</span></span>' in head
    who = re.search(r'<span class="ev-who">.*?</span></span></span>|<span class="ev-who">.*?</span>(?=<span class="what">)', head, re.DOTALL).group(0)
    assert not re.search(r"\+\d", who), "no executive is folded into a +n"


# --- the calendar view: one row per executive ---------------------------------

def _cal_rows(page):
    return re.findall(r'<tr class="cal-exec".*?</tr>', page, re.DOTALL)


def test_the_page_is_called_week_ahead(data):
    page = _render(data)
    assert "<h1><b>Week Ahead</b></h1>" in page
    assert "<title>Week Ahead -" in page


def test_the_calendar_has_a_row_for_every_executive_with_an_activity(data):
    names = {p["name"] for a in data["activities"] if not a["support"] for p in a["people"]}
    rows = _cal_rows(_render(data))
    assert len(rows) == len(names)
    for name in names:
        assert coming_up_render.esc(name) in "".join(rows)


def test_a_focus_week_activity_sits_in_the_row_and_day_of_each_executive(data):
    page = _render(data)
    focus = [a for a in data["activities"] if not a["support"] and a["week"] == 0]
    for a in focus:
        for person in a["people"]:
            row = next(r for r in _cal_rows(page) if f'data-exec="{coming_up_render.esc_attr(person["name"])}"' in r)
            cell = re.search(rf'<td data-day="{a["day"]}">(.*?)</td>', row, re.DOTALL).group(1)
            assert f'data-key="{a["key"]}"' in cell


def test_later_weeks_are_one_column_in_date_order(data):
    page = _render(data)
    for row in _cal_rows(page):
        later = re.findall(r'<button class="later-item" data-key="(\w+)"', row)
        days = [next(a for a in data["activities"] if a["key"] == k)["day"] for k in later]
        assert days == sorted(days)
        assert all(next(a for a in data["activities"] if a["key"] == k)["week"] > 0 for k in later)


def test_supporting_activities_have_no_calendar_row(data):
    page = _render(data)
    support = [a for a in data["activities"] if a["support"]]
    assert support
    for a in support:
        assert f'class="pcell' not in "".join(re.findall(rf'<button[^>]*data-key="{a["key"]}"[^>]*>', page)
                                              ) or all('class="row' in b for b in re.findall(rf'<button[^>]*data-key="{a["key"]}"[^>]*>', page))
        assert not any(f'data-key="{a["key"]}"' in r for r in _cal_rows(page))


def test_the_calendar_groups_executives_by_level(data):
    page = _render(data)
    groups = re.findall(r'<tr class="grp"><th[^>]*>(.*?)</th>', page)
    assert groups == ["Board of Directors", "GEB", "GEB-1"]


def test_an_activity_with_two_executives_is_in_both_rows_and_counted_once(data):
    page = _render(data)
    two = next(a for a in data["activities"] if not a["support"] and a["week"] == 0 and len(a["people"]) == 2)
    holders = [r for r in _cal_rows(page) if f'data-key="{two["key"]}"' in r]
    assert len(holders) == 2
    head = re.search(rf'<th scope="col" data-day="{two["day"]}">.*?<small>(\d+) ', page).group(1)
    same_day = [a for a in data["activities"] if not a["support"] and a["day"] == two["day"] and a["week"] == 0]
    assert int(head) == len(same_day)


def test_markup_in_an_executive_name_stays_text_in_the_calendar(data):
    hostile = copy.deepcopy(data)
    hostile["activities"][0]["people"][0]["name"] = 'A "B" <i>x</i>'
    page = _render(hostile)
    assert "<i>x</i>" not in page
    assert "A &quot;B&quot; &lt;i&gt;x&lt;/i&gt;" in page or "A &quot;B&quot; &lt;i&gt;x&lt;/i&gt;" in "".join(_cal_rows(page))


def test_a_row_leads_its_grey_line_with_the_start_time(data):
    data = copy.deepcopy(data)
    timed = data["activities"][0]
    timed["time"] = "09:00 New York time"
    data["activities"][1]["time"] = ""
    rows = _rows(_render(data))
    sub = re.search(r'<span class="what-sub">(.*?)</span>', rows[0]).group(1)
    assert sub.startswith("09:00 New York time · ")
    untimed = re.search(r'<span class="what-sub">(.*?)</span>', rows[1]).group(1)
    assert not re.match(r"\d\d:\d\d", untimed)


def test_the_drawer_data_carries_the_start_time(data):
    data = copy.deepcopy(data)
    data["activities"][0]["time"] = "09:00 New York time"
    import html
    payload = json.loads(html.unescape(BOARD_DATA.search(_render(data)).group(1)))
    assert payload["activities"]["a0"]["time"] == "09:00 New York time"
