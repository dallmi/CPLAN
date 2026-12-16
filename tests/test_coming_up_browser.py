"""The coming-up board's script, driven in a real browser.

Skipped where Playwright or its browser is not installed. The page is the
committed golden file, so this exercises exactly what ships.
"""

import re
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

GOLDEN = Path(__file__).resolve().parents[1] / "pipeline" / "dashboard" / "coming-up.golden.html"


@pytest.fixture(scope="module")
def page():
    with sync_api.sync_playwright() as p:
        browser = None
        # Playwright's own build first; an installed Chrome when the venv's
        # Playwright version has no matching download on this machine.
        for options in ({}, {"channel": "chrome"}):
            try:
                browser = p.chromium.launch(**options)
                break
            except Exception as exc:  # noqa: BLE001 - no usable browser binary
                reason = exc
        if browser is None:
            pytest.skip(f"no Playwright browser: {reason}")
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        messages = []
        page.on("console", lambda m: messages.append(m) if m.type in ("error", "warning") else None)
        page.on("pageerror", lambda e: messages.append(e))
        page.messages = messages
        yield page
        browser.close()


def _open(page):
    # Every test starts from the screen view: emulation outlives a test on
    # the shared page, and a print view left behind hides the controls.
    page.emulate_media(media="screen")
    page.set_viewport_size({"width": 1440, "height": 1000})
    page.goto(GOLDEN.as_uri())
    page.messages.clear()


def _pick(page, group, value):
    """Tick one value in a filter of the bar, as a reader does, and close it."""
    page.click(f"#f-{group} .cp-trigger")
    boxes = page.locator(f"#f-{group} input[type=checkbox]")
    # Found by value in script, so a name with quotes needs no selector escaping.
    index = boxes.evaluate_all("(bs, v) => bs.findIndex(b => b.value === v)", value)
    assert index >= 0, f"{value!r} is not offered under {group}"
    boxes.nth(index).check()
    page.keyboard.press("Escape")
    assert page.locator(f"#f-{group} .cp-pop").is_hidden()


def _chosen(page, group):
    return page.eval_on_selector_all(f"#f-{group} input:checked", "bs => bs.map(b => b.value)")


def _clear(page):
    page.click("#chip-clear")


def _week_state(page):
    return page.eval_on_selector_all(
        ".week", "ws => ws.map(w => [w.classList.contains('open'), w.querySelector('.wk-sum').textContent])")


def test_only_the_focus_week_is_open_on_load(page):
    _open(page)
    assert [open_ for open_, _ in _week_state(page)] == [True, False, False, False]


def test_search_opens_the_weeks_it_finds_something_in(page):
    _open(page)
    page.fill("#q", "investor")
    page.wait_for_timeout(300)
    state = _week_state(page)
    assert state[1][0] is True
    assert state[3] == [False, "No matching activities"]


def test_the_drawer_opens_and_returns_focus_on_escape(page):
    _open(page)
    row = page.locator(".row").first
    row.focus()
    row.click()
    assert page.locator("#drawer.on").count() == 1
    assert page.text_content("#dr-title") == row.locator(".what-title").evaluate(
        "el => el.firstChild.textContent")
    page.keyboard.press("Escape")
    assert page.locator("#drawer.on").count() == 0
    assert page.evaluate("document.activeElement.classList.contains('row')")
    assert page.messages == []


def test_print_opens_every_week_and_restores_afterwards(page):
    _open(page)
    page.evaluate("window.dispatchEvent(new Event('beforeprint'))")
    assert all(open_ for open_, _ in _week_state(page))
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    assert [open_ for open_, _ in _week_state(page)] == [True, False, False, False]


def test_a_filter_narrows_rows_tiles_and_counts(page):
    _open(page)
    assert page.locator("#chip-clear").count() == 0
    _pick(page, "type", "External")
    visible = page.eval_on_selector_all(".row", "rs => rs.filter(r => !r.hidden).map(r => r.dataset.type)")
    assert visible and set(visible) == {"External"}
    assert page.text_content('[data-tile="internal"]') == "0"
    assert page.locator("#chip-clear").count() == 1
    assert "Type: External" in page.text_content("#filter-chips")
    assert page.inner_text("#f-type .cp-count") == "(1)"


def test_the_drawer_words_lead_time_on_edge_values(page, tmp_path):
    import json

    from pipeline.report.coming_up_render import build_view, render

    data = json.loads(GOLDEN.with_name("coming-up.sample.json").read_text(encoding="utf-8"))
    data["activities"][0]["lead_time_days"] = -3
    data["activities"][1]["lead_time_days"] = 1
    variant = tmp_path / "variant.html"
    variant.write_text(render(build_view(data)), encoding="utf-8")
    page.goto(variant.as_uri())
    texts = []
    for key in ("a0", "a1"):
        page.click(f'.row[data-key="{key}"]')
        texts.append(page.text_content("#dr-body"))
        page.keyboard.press("Escape")
    assert "Entered 3 days after its start date" in texts[0] or "3 days after its start date" in texts[0]
    assert "-3" not in texts[0]
    assert "1 day before its date" in texts[1] and "1 days" not in texts[1]



# --- events -------------------------------------------------------------------

def test_events_collapse_on_load(page):
    _open(page)
    assert page.locator(".event").count() == 4
    assert page.locator(".event.open").count() == 0


def test_a_search_hit_in_a_supporting_activity_opens_its_event(page):
    _open(page)
    page.fill("#q", "media release")
    page.wait_for_timeout(300)
    event = page.locator('.event[data-event="eINV"]')
    assert event.evaluate("e => e.classList.contains('open') && !e.hidden")
    visible = event.locator(".row").evaluate_all("rs => rs.filter(r => !r.hidden).length")
    assert visible == 1
    # Supporting activities are never counted: nothing in the focus week matches.
    assert page.text_content('[data-tile="count"]') == "0"
    summary = page.text_content('.week[data-week="1"] .wk-sum')
    assert "1 event" in summary and "No matching" not in summary


def test_the_event_drawer_lists_and_opens_its_activities(page):
    _open(page)
    page.click('.week[data-week="1"] .week-head')
    page.click('.event[data-event="eINV"] .ev-open')
    assert page.text_content("#dr-title") == "Investor Day 2026"
    assert page.locator("#dr-body .dr-list li").count() == 8
    page.locator("#dr-body .dr-list .dr-link").first.click()
    assert page.text_content("#dr-title") == "Pre-brief for managing directors"
    assert page.locator("#dr-event").count() == 1
    page.click("#dr-event")
    assert page.text_content("#dr-title") == "Investor Day 2026"
    page.keyboard.press("Escape")


def test_closing_a_drawer_opened_from_the_top_line_leaves_no_focus_inside(page):
    _open(page)
    opener = page.locator('.week[data-week="1"] .wk-top button').first
    opener.focus()
    opener.click()
    assert page.locator("#drawer.on").count() == 1
    # The Top line is rebuilt on every filter change: the opener can be gone.
    page.evaluate("document.querySelector('.week[data-week=\\'1\\'] .wk-top-items').textContent = ''")
    page.keyboard.press("Escape")
    assert page.evaluate("!document.getElementById('drawer').contains(document.activeElement)")
    assert [m for m in page.messages if "aria-hidden" in str(getattr(m, "text", m))] == []


def test_print_opens_every_event(page):
    _open(page)
    page.evaluate("window.dispatchEvent(new Event('beforeprint'))")
    assert page.locator(".event.open").count() == 4
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    assert page.locator(".event.open").count() == 0


def test_a_week_figure_never_counts_a_supporting_activity(page):
    _open(page)
    sums = page.eval_on_selector_all(".week", "ws => ws.map(w => w.querySelector('.wk-sum-text').textContent)")
    assert sums[1].startswith("9 activities")



def _variant(page, tmp_path, change):
    import json

    from pipeline.report.coming_up_render import build_view, render

    data = json.loads(GOLDEN.with_name("coming-up.sample.json").read_text(encoding="utf-8"))
    change(data)
    target = tmp_path / "variant.html"
    target.write_text(render(build_view(data)), encoding="utf-8")
    page.goto(target.as_uri())
    page.messages.clear()
    return data


def test_a_strip_day_with_only_event_children_opens_the_event(page):
    _open(page)
    page.click('.sd[data-day="2026-12-10"]')
    page.wait_for_timeout(200)
    assert page.evaluate("document.querySelector('.week[data-week=\\'1\\']').classList.contains('open')")
    assert page.evaluate("document.querySelector('.event[data-event=\\'eINV\\']').classList.contains('open')")


def test_an_event_opened_by_search_can_be_folded(page):
    _open(page)
    page.fill("#q", "investor")
    page.wait_for_timeout(300)
    head = page.locator('.event[data-event="eINV"] .event-head')
    head.click()
    assert not page.evaluate("document.querySelector('.event[data-event=\\'eINV\\']').classList.contains('open')")
    assert head.get_attribute("aria-expanded") == "false"


def test_the_event_drawer_opens_from_the_keyboard(page):
    _open(page)
    page.click('.week[data-week="1"] .week-head')
    button = page.locator('.event[data-event="eINV"] .ev-open')
    button.focus()
    page.keyboard.press("Enter")
    assert page.text_content("#dr-title") == "Investor Day 2026"
    page.keyboard.press("Escape")


def test_the_event_drawer_flags_p1_like_the_event_row(page, tmp_path):
    def only_support_is_p1(data):
        for a in data["activities"]:
            if a["event"] == "eACF":
                a["priority"] = 1 if a["support"] else 3
                a["type"] = 'External<b>x</b>' if a["support"] else a["type"]
    _variant(page, tmp_path, only_support_is_p1)
    page.click('.event[data-event="eACF"] .ev-open')
    assert page.locator("#dr-flags .flag.p1").count() == 1
    body = page.inner_html("#dr-body")
    assert "<b>x</b>" not in body and "&lt;b&gt;x" in body


def test_an_oversized_pack_is_described_as_such_in_the_drawer(page, tmp_path):
    def oversized(data):
        a = data["activities"][0]
        a["pack_key"], a["pack"], a["pack_count"] = "BIG", "Big pack", 31
    _variant(page, tmp_path, oversized)
    page.click('.row[data-key="a0"]')
    text = page.text_content("#dr-body")
    assert "not grouped: 31 activities in this horizon" in text
    assert "no other activity" not in text


# --- executive filter -------------------------------------------------------------

def _visible_leaders(page):
    return page.eval_on_selector_all(
        ".row", "rs => rs.filter(r => !r.hidden && r.dataset.support === '0')"
                ".map(r => JSON.parse(r.dataset.people))")


def test_choosing_an_executive_filters_rows_events_and_tiles(page):
    _open(page)
    _pick(page, "person", "Group CFO")
    people = _visible_leaders(page)
    assert people and all("Group CFO" in p for p in people)
    assert page.text_content('[data-tile="count"]') == "1"
    page.click('.week[data-week="1"] .week-head')
    event = page.locator('.event[data-event="eINV"]')
    assert event.evaluate("e => !e.hidden")
    shown = event.locator(".row").evaluate_all("rs => rs.filter(r => !r.hidden).length")
    assert shown == 1
    assert "Group CFO" in page.text_content("#print-filters")


def test_clear_all_clears_the_executive(page):
    _open(page)
    _pick(page, "person", "Group CFO")
    _clear(page)
    assert _chosen(page, "person") == []
    assert len(_visible_leaders(page)) == 31


def test_removing_a_chip_drops_only_its_filter(page):
    _open(page)
    _pick(page, "person", "Group CFO")
    _pick(page, "type", "External")
    page.click('#filter-chips .x[data-g="type"]')
    assert _chosen(page, "person") == ["Group CFO"] and _chosen(page, "type") == []
    people = _visible_leaders(page)
    assert people and all("Group CFO" in p for p in people)


def test_two_executives_show_the_activities_of_either(page):
    _open(page)
    _pick(page, "person", "Group CFO")
    one = len(_visible_leaders(page))
    _pick(page, "person", "Group CEO")
    people = _visible_leaders(page)
    assert len(people) > one
    assert all("Group CFO" in p or "Group CEO" in p for p in people)
    assert "executive Group CFO, Group CEO" in page.text_content("#print-filters")


def test_an_advanced_filter_narrows_the_list(page):
    _open(page)
    assert page.locator("#filter-adv").is_hidden()
    page.click("#adv-toggle")
    _pick(page, "region", "APAC")
    regions = page.evaluate("""() => {
        const detail = JSON.parse(document.getElementById('board-data').textContent).activities;
        return [...document.querySelectorAll('.row')].filter(r => !r.hidden && r.dataset.support === '0')
          .map(r => detail[r.dataset.key].region); }""")
    assert regions and set(regions) == {"APAC"}
    assert page.inner_text("#adv-count") == "(1)"
    assert "region APAC" in page.text_content("#print-filters")


def test_a_filter_counts_what_each_value_would_show(page):
    _open(page)
    _pick(page, "type", "External")
    page.click("#f-person .cp-trigger")
    counts = page.eval_on_selector_all(
        "#f-person .cp-opt", "os => Object.fromEntries(os.map(o => [o.querySelector('input').value, +o.querySelector('.n').textContent]))")
    page.keyboard.press("Escape")
    _pick(page, "person", "Group CFO")
    assert len(_visible_leaders(page)) == counts["Group CFO"]


def test_the_notes_on_the_data_open_in_the_panel_not_on_the_page(page):
    _open(page)
    assert page.locator("#about-content").is_hidden()
    page.click("#about")
    assert page.locator("#drawer.on").count() == 1
    body = page.inner_text("#dr-body")
    assert "Sprinklr" not in body and "Communication planning system" in body
    # The terms are a list to look up, not a paragraph to read.
    terms = page.eval_on_selector_all("#dr-body .terms dt", "els => els.map(e => e.textContent)")
    assert terms[:3] == ["Non-public", "Incomplete", "Event"]
    assert terms[3:6] == ["Series", "Supporting", "Short notice"]
    assert "Every entry is a plan" not in body
    assert page.is_hidden("#dr-prev") and page.is_hidden("#dr-next")
    page.keyboard.press("Escape")
    assert page.locator("#drawer.on").count() == 0
    assert page.evaluate("document.activeElement.id") == "about"
    assert page.messages == []


def test_the_detail_panel_closes_from_the_cross_at_the_top(page):
    _open(page)
    page.locator(".row").first.click()
    assert page.locator("#drawer.on").count() == 1
    page.click("#dr-x")
    assert page.locator("#drawer.on").count() == 0


def test_an_executive_and_a_priority_can_leave_nothing(page):
    _open(page)
    _pick(page, "person", "Group CFO")
    _pick(page, "pri", "4")
    assert _visible_leaders(page) == []
    assert page.text_content('[data-tile="count"]') == "0"
    _clear(page)
    assert _chosen(page, "person") == [] and _chosen(page, "pri") == []
    assert len(_visible_leaders(page)) == 31


def test_the_bod_level_filters_to_the_board(page):
    _open(page)
    _pick(page, "lvl", "BoD")
    people = _visible_leaders(page)
    assert people == [["Chairman", "Group CEO"]]


def test_an_executive_with_an_odd_name_can_be_chosen(page, tmp_path):
    odd = 'Quote "Q" <i>x</i> | Bar & \'s'

    def rename(data):
        for a in data["activities"]:
            for p in a["people"]:
                if p["name"] == "Group CFO":
                    p["name"] = odd
        for e in data["executives"]:
            if e["name"] == "Group CFO":
                e["name"] = odd
    _variant(page, tmp_path, rename)
    _pick(page, "person", odd)
    people = _visible_leaders(page)
    assert people and all(odd in p for p in people)
    assert page.text_content('[data-tile="count"]') == "1"
    # The legend's own <i> dot is the only one; none was made from the name.
    assert page.locator("i", has_text="x").count() == 0
    assert page.messages == []



def test_a_series_activity_explains_itself_in_the_drawer(page, tmp_path):
    def series(data):
        a = next(x for x in data["activities"] if x["title"] == "Client letter: market outlook")
        a["series"], a["pack"], a["pack_count"] = "Client letter series 2026", "Client letter series 2026", 5
    data = _variant(page, tmp_path, series)
    key = next(a["key"] for a in data["activities"] if a["title"] == "Client letter: market outlook")
    page.click(f'.row[data-key="{key}"]')
    text = page.text_content("#dr-body")
    assert "series; its other activities are not shown" in text
    assert "not grouped: 5 activities" not in text
    assert page.locator("#dr-flags .flag.sup", has_text="Series").count() == 1


# --- Excel export ---------------------------------------------------------------

def _download(page, tmp_path, period):
    from openpyxl import load_workbook
    page.click("#xlsx")
    with page.expect_download() as info:
        page.click(f'#xlsx-pop .menu-item[data-period="{period}"]')
    assert page.locator("#xlsx-pop").is_hidden()
    download = info.value
    target = tmp_path / download.suggested_filename
    download.save_as(target)
    return download.suggested_filename, load_workbook(target)


# Three title lines and a spacer sit above the header.
HEAD = 5
FIRST = HEAD + 1


def _expected_rows(page, week_selector):
    return page.evaluate(
        "sel => { const ws = [...document.querySelectorAll(sel)];"
        " return ws.reduce((n, w) => n + [...w.querySelectorAll('.row')].filter(r => !r.hidden && !r.closest('.event[hidden]')).length"
        " + [...w.querySelectorAll('.event')].filter(e => !e.hidden).length, 0); }", week_selector)


def test_the_excel_export_of_next_week(page, tmp_path):
    import datetime as dt
    _open(page)
    name, wb = _download(page, tmp_path, "focus")
    assert name == "CPLAN_coming-up_2026-W49.xlsx"
    ws = wb.active
    assert ws.title == "Coming up"
    header = [c.value for c in ws[HEAD]]
    assert header[:6] == ["Date", "Day", "Week", "Executives", "Level", "Activity"]
    assert "Event / series" in header and "Tracking ID" in header
    assert ws.max_row - HEAD == _expected_rows(page, '.week[data-week="0"]')
    assert isinstance(ws.cell(FIRST, 1).value, dt.datetime) and ws.cell(FIRST, 1).value.hour == 0
    forum = next(r for r in range(FIRST, ws.max_row + 1) if ws.cell(r, 6).value == "Asia client forum 2026")
    assert ws.cell(forum, 6).font.b
    assert ws.row_dimensions[forum + 1].outline_level == 1
    assert ws.cell(forum + 2, 13).value.startswith("Supporting")


def test_the_excel_export_of_all_weeks_follows_the_filters(page, tmp_path):
    _open(page)
    name, wb = _download(page, tmp_path, "all")
    assert name == "CPLAN_coming-up_2026-W49_to_2026-W52.xlsx"
    full = wb.active.max_row - HEAD
    assert full == _expected_rows(page, ".week")
    assert wb.active["A2"].value.startswith("Unfiltered")
    _pick(page, "person", "Group CFO")
    _, narrowed = _download(page, tmp_path / "cfo", "all")
    executives = [narrowed.active.cell(r, 4).value for r in range(FIRST, narrowed.active.max_row + 1)]
    assert 0 < len(executives) < full
    assert narrowed.active["A2"].value == page.text_content("#print-filters")
    assert "executive Group CFO" in narrowed.active["A2"].value
    assert all("Group CFO" in e for e in executives if e)


# --- one-pager ------------------------------------------------------------------

def _onepager(page, opened=True):
    """Open the One-pager's print route (Alt-click), and look at the print."""
    if opened:
        _open(page)
    page.evaluate("window.print = () => {}")
    page.click("#onepager", modifiers=["Alt"])
    page.emulate_media(media="print")


def _shown(page, selector):
    return page.eval_on_selector_all(selector, "els => els.filter(e => e.offsetParent !== null).length")


def _screen(page):
    page.emulate_media(media="screen")
    page.evaluate("document.documentElement.classList.remove('onepager')")


def _pages(page, tmp_path):
    # Counted on a real PDF with the sheet's own A4 landscape page and margins,
    # and without background graphics: what Save as PDF produces by default.
    target = tmp_path / "one-pager.pdf"
    page.pdf(path=str(target), prefer_css_page_size=True)
    data = target.read_bytes()
    return data.count(b"/Type /Page") - data.count(b"/Type /Pages")


def test_the_one_pager_prints_its_own_sheet_and_nothing_else(page):
    _onepager(page)
    try:
        assert _shown(page, "#op-sheet") == 1
        assert _shown(page, ".page") == 0 and _shown(page, ".topbar") == 0
        # Every GEB/GEB-1 activity of next week once, no supporting ones.
        assert _shown(page, ".op-card") == 14
        assert _shown(page, ".op-day") == 5
        assert _shown(page, ".op-ahead li") == 3
        assert page.text_content(".op-fig.p1 b") == "3"
        assert page.locator(".op-list:not(.op-ahead) li").count() == 4
        assert _shown(page, ".op-full") == 0
        # The page says it under the title; the sheet stays on the week.
        assert "Sprinklr" not in page.text_content("#op-sheet")
        assert "Plans, not confirmations" not in page.text_content("#op-sheet")
        assert page.messages == []
    finally:
        _screen(page)


def test_the_one_pager_fits_one_a4_page(page, tmp_path):
    _onepager(page)
    try:
        assert _pages(page, tmp_path) == 1
    finally:
        _screen(page)


def _fuller(times):
    def change(data):
        extra = []
        for n in range(1, times):
            for a in data["activities"]:
                if "2026-11-30" <= a["day"] <= "2026-12-04" and not a.get("pack"):
                    b = dict(a, key=f"{a['key']}x{n}", title=f"{a['title']} ({n + 1})")
                    extra.append(b)
        data["activities"] += extra
    return change


def test_a_busy_week_still_fits_one_page(page, tmp_path):
    _variant(page, tmp_path, _fuller(3))
    _onepager(page, opened=False)
    try:
        assert _pages(page, tmp_path) == 1
        # Nothing was left out, so there is no second page.
        assert page.locator(".op-card.cut").count() == 0
        assert page.locator(".op-full:not([hidden])").count() == 0
    finally:
        _screen(page)


def test_a_week_too_full_for_one_page_adds_the_full_list(page, tmp_path):
    _variant(page, tmp_path, _fuller(6))
    _onepager(page, opened=False)
    try:
        # Page 1 keeps its shape; the full list takes pages 2 and 3.
        assert _pages(page, tmp_path) == 3
        # (Read from the markup: the PDF's afterprint has already ended the print view.)
        # The busiest days show their most important activities and point to the list.
        mores = page.eval_on_selector_all(".op-day .more:not([hidden])", "els => els.map(e => e.textContent)")
        assert mores and all(m.endswith("more in the full list") for m in mores)
        assert page.locator(".op-day").first.locator(".op-card").first.evaluate(
            "c => c.classList.contains('p1')")
        # Each list page has its own head; a day carried over says so.
        heads = page.eval_on_selector_all(".op-full:not([hidden]) h2", "els => els.map(e => e.textContent)")
        assert heads == ["Week Ahead · Week 49 · full list", "Week Ahead · Week 49 · full list, continued"]
        # Every activity of the week is on the list, each once.
        assert page.locator(".op-row:not(.op-rest)").count() == page.locator(".op-card").count()
        assert page.locator(".op-row.p1").count() == int(page.text_content(".op-fig.p1 b"))
        assert page.locator(".op-rest").count() == 0
    finally:
        _screen(page)


def test_the_one_pager_never_prints_a_fourth_page(page, tmp_path):
    _variant(page, tmp_path, _fuller(12))
    _onepager(page, opened=False)
    try:
        assert _pages(page, tmp_path) == 3
        # The list went to one line a row, then each day counts what it leaves out.
        assert page.locator(".op-full.op-l1").count() == 2
        rests = page.eval_on_selector_all(".op-rest", "els => els.map(e => e.textContent)")
        assert rests and all(r.endswith("the Excel export lists them all") for r in rests)
    finally:
        _screen(page)


def test_the_one_pager_follows_the_filters_and_says_so(page):
    _open(page)
    _pick(page, "person", "Group CFO")
    _onepager(page, opened=False)
    try:
        whos = page.eval_on_selector_all(".op-card .op-who", "els => els.map(e => e.textContent)")
        assert whos and all("Group CFO" in w for w in whos)
        assert "executive Group CFO" in page.text_content(".op-filter")
    finally:
        _screen(page)


def test_the_one_pager_names_the_pdf_after_the_week(page):
    _onepager(page)
    try:
        assert page.title().startswith("Week Ahead - Week 49 - Mon 30 Nov")
    finally:
        _screen(page)


def test_the_one_pager_button_cleans_up_after_printing(page):
    _open(page)
    page.evaluate("window.print = () => window.dispatchEvent(new Event('afterprint'))")
    page.click("#onepager", modifiers=["Alt"])
    assert not page.evaluate("document.documentElement.classList.contains('onepager')")


def test_the_one_pager_leaves_a_folded_focus_week_folded(page):
    _open(page)
    page.click('.week[data-week="0"] .week-head')
    page.evaluate("window.print = () => window.dispatchEvent(new Event('afterprint'))")
    page.click("#onepager", modifiers=["Alt"])
    assert not page.locator('.week[data-week="0"]').evaluate("e => e.classList.contains('open')")


# --- the one-pager PDF, saved without a dialog ------------------------------------

def _save_pdf(page):
    """Press One-pager PDF as a reader does: the file goes to the downloads."""
    page.evaluate("() => { window.printed = false; window.print = () => { window.printed = true; }; }")
    with page.expect_download() as info:
        page.click("#onepager")
    assert page.evaluate("window.printed") is False, "the button must not open the print dialog"
    download = info.value
    return download.suggested_filename, Path(download.path()).read_bytes()


def _pdf_pages(data):
    return len(re.findall(rb"/Type /Page\b(?!s)", data))


def _pdf_words(data):
    """Every word the PDF shows, in order -- read independently of pdf.js."""
    def unescape(m):
        e = m.group(1)
        return chr(int(e, 8)) if len(e) == 3 else e
    return [re.sub(r"\\([0-7]{3}|.)", unescape, m.group(1)).encode("latin-1").decode("cp1252")
            for m in re.finditer(r"\(((?:\\.|[^\\)])*)\) Tj", data.decode("latin-1"))]


def _sheet_words(page):
    """Every word the printed sheet shows, in order, as the browser reads it."""
    page.click("#onepager", modifiers=["Alt"])
    page.emulate_media(media="print")
    try:
        return page.evaluate("() => [...document.querySelectorAll('#op-sheet .op-p1, #op-sheet .op-full:not([hidden])')]"
                             ".map(e => e.innerText).join(' ')").split()
    finally:
        _screen(page)


def test_the_one_pager_button_saves_a_landscape_pdf_without_a_dialog(page):
    _open(page)
    name, data = _save_pdf(page)
    assert name == "Week Ahead - Week 49 - Mon 30 Nov – Sun 6 Dec 2026.pdf"
    assert data.startswith(b"%PDF-1.4") and data.rstrip().endswith(b"%%EOF")
    assert _pdf_pages(data) == 1
    assert b"/MediaBox [0 0 841.89 595.28]" in data          # A4 landscape
    # Every object sits where the cross-reference table says it does.
    text = data.decode("latin-1")
    table = text[int(re.search(r"startxref\n(\d+)", text).group(1)):]
    offsets = [int(o) for o in re.findall(r"(\d{10}) 00000 n", table)]
    assert offsets and all(text.startswith(f"{i + 1} 0 obj", o) for i, o in enumerate(offsets))
    assert page.messages == []


def test_the_pdf_shows_every_word_of_the_sheet_and_nothing_else(page):
    # The PDF is drawn from the laid-out sheet: change the sheet and the PDF
    # follows. This holds the two together word for word.
    _open(page)
    _, data = _save_pdf(page)
    # Compared as one run of characters: the browser reads "Internal" and
    # "External" around an empty legend mark as one word, the PDF as two.
    assert "".join(_pdf_words(data)) == "".join(_sheet_words(page))


@pytest.mark.parametrize("today, monday", [
    ("2025-03-17", "17 Mar"), ("2025-03-19", "17 Mar"), ("2025-03-20", "17 Mar"),
    ("2025-03-14", "17 Mar"),
])
def test_the_one_pager_runs_monday_to_friday_on_any_day(page, tmp_path, monkeypatch, today, monday):
    """Built on a Wednesday it once ran Wednesday to Sunday, with two empty
    weekend columns: the week started on the day of the refresh."""
    from datetime import date

    from pipeline.scripts import report_coming_up
    from tests.report_fixtures import write_activity_csvs

    monkeypatch.setattr("pipeline.report.membership.default_path", lambda directory: None)
    write_activity_csvs(tmp_path / "csv")
    out = tmp_path / "week.html"
    report_coming_up.build(today=date.fromisoformat(today), input_dir=tmp_path / "csv", out=out)
    page.emulate_media(media="screen")
    page.goto(out.as_uri())
    page.evaluate("window.print = () => {}")
    page.click("#onepager", modifiers=["Alt"])
    heads = page.eval_on_selector_all("#op-sheet .op-day h4", "hs => hs.map(h => h.textContent)")
    assert [h.split()[0] for h in heads] == ["Mon", "Tue", "Wed", "Thu", "Fri"]
    assert heads[0].endswith(monday)


def test_a_name_wrapped_at_its_hyphen_is_drawn_line_by_line(page):
    """A double-barrelled name broken after its hyphen was once drawn as one
    word on the second line, stretched to the width of the whole column."""
    _open(page)
    text = page.evaluate("""async () => {
        const box = document.createElement("div");
        box.style.cssText = "position: absolute; left: 0; top: 0; width: 170px; font: 600 14px/18px Arial, Helvetica, sans-serif";
        box.textContent = "Anna Example Muster-Beispiel";
        document.body.append(box);
        const blob = window.CplanPdf.fromElements([box], {width: 297, height: 210, left: 12, top: 10});
        box.remove();
        return blob.text();
    }""")
    drawn = re.findall(r"([\d.]+) Tz 1 0 0 1 ([\d.]+) ([\d.]+) Tm \((.*?)\) Tj", text)
    assert [w for *_, w in drawn] == ["Anna", "Example", "Muster-", "Beispiel"]
    assert all(90 <= float(stretch) <= 110 for stretch, *_ in drawn), drawn
    assert float(drawn[3][2]) < float(drawn[2][2]), "the second half sits on the next line"


def _double_names(times):
    def change(data):
        for a in data["activities"]:
            for p in a["people"]:
                p["name"] = "Sabrina Muster-Beispiel"
            a["people"] = a["people"] + [{"name": "Jean-Pierre Example", "level": "GEB-1"}]
            a["time"] = "09:00 Zurich time"
        _fuller(times)(data)
    return change


@pytest.mark.parametrize("times", [1, 3, 6, 12])
def test_a_double_barrelled_name_stays_on_one_line(page, tmp_path, times):
    """At every density: "Muster-Beispiel" moves to the next line whole."""
    _variant(page, tmp_path, _double_names(times))
    _, data = _save_pdf(page)
    words = _pdf_words(data)
    assert any(w.startswith("Muster-Beispiel") for w in words)
    assert not any(w in ("Muster-", "Jean-") for w in words)
    _onepager(page, opened=False)
    try:
        # Lines, not boxes: a name cut by an ellipsis has two boxes on one line.
        broken = page.evaluate("""() => [...document.querySelectorAll('#op-sheet .op-keep')]
            .filter(e => new Set([...e.getClientRects()].map(r => Math.round(r.top))).size > 1)
            .map(e => e.textContent)""")
        assert page.locator("#op-sheet .op-keep").count() > 0 and broken == []
    finally:
        _screen(page)


def test_a_cut_line_of_several_pieces_ends_in_one_ellipsis(page):
    _open(page)
    text = page.evaluate("""async () => {
        const box = document.createElement("div");
        box.style.cssText = "position: absolute; left: 0; top: 0; width: 120px; font: 600 14px/18px Arial, Helvetica, sans-serif;" +
          " white-space: nowrap; overflow: hidden; text-overflow: ellipsis";
        box.innerHTML = "Anna <span>Muster-Beispiel</span>, Example, <span>Jean-Pierre</span> Example";
        document.body.append(box);
        const blob = window.CplanPdf.fromElements([box], {width: 297, height: 210, left: 12, top: 10});
        box.remove();
        return blob.text();
    }""")
    words = _pdf_words(text.encode("latin-1"))
    assert words[0] == "Anna" and words[-1] == "\u2026"
    assert len([w for w in words if w == "\u2026"]) == 1, words


@pytest.mark.parametrize("nothing_at_all", [False, True])
def test_an_empty_week_still_gives_a_one_pager(page, tmp_path, nothing_at_all):
    """The page lists no days for a week with no activity, and the button once
    failed without a word because it read the Monday from that list."""
    def change(data):
        kept = [] if nothing_at_all else [a for a in data["activities"] if a["week"] > 0]
        # Single activities only: an event may have lost its leadership rows.
        data["activities"] = [dict(a, event="") for a in kept if not a.get("support")]
        data["events"] = {}

    _variant(page, tmp_path, change)
    name, data = _save_pdf(page)
    assert name == "Week Ahead - Week 49 - Mon 30 Nov – Sun 6 Dec 2026.pdf"
    assert _pdf_pages(data) == 1
    words = " ".join(_pdf_words(data))
    assert words.count("Nothing planned") == 5
    assert all(day in words for day in ("30 Nov", "1 Dec", "2 Dec", "3 Dec", "4 Dec"))
    assert ("Nothing entered yet" in words) is nothing_at_all
    assert page.messages == []


def test_a_filtered_pdf_is_the_filtered_sheet(page):
    _open(page)
    _pick(page, "person", "Group CFO")
    _, data = _save_pdf(page)
    words = _pdf_words(data)
    assert "".join(words) == "".join(_sheet_words(page))
    assert "CFO" in words and "Investment" not in " ".join(words)


@pytest.mark.parametrize("times, pages", [(3, 1), (6, 3), (12, 3)])
def test_a_busy_week_gives_the_pdf_the_pages_of_the_print(page, tmp_path, times, pages):
    _variant(page, tmp_path, _fuller(times))
    _, data = _save_pdf(page)
    assert _pdf_pages(data) == pages
    _onepager(page, opened=False)
    try:
        assert _pages(page, tmp_path) == pages
    finally:
        _screen(page)
    if times > 3:
        # Cut text ends in an ellipsis, as on the sheet; whole words match.
        words, sheet = _pdf_words(data), _sheet_words(page)
        assert any(w.endswith("\u2026") for w in words)
        assert "full list" in " ".join(words)
        joined = "".join(sheet)
        assert all(w in joined for w in words if not w.endswith("\u2026"))


def test_the_sheet_uses_only_what_the_pdf_writer_draws(page, tmp_path):
    # pdf.js draws text, solid borders and solid fills. A sheet that needs
    # more -- an image, generated content, rounded corners, a shadow -- must
    # teach pdf.js first; until then the PDF would silently miss it.
    _variant(page, tmp_path, _fuller(12))
    _onepager(page, opened=False)
    try:
        problems = page.evaluate("""() => {
          const out = [];
          for (const el of document.querySelectorAll('#op-sheet, #op-sheet *')) {
            if (!el.getClientRects().length) continue;
            const cs = getComputedStyle(el), tag = el.tagName.toLowerCase(), say = m => out.push(tag + '.' + el.className + ': ' + m);
            if (['img', 'svg', 'canvas', 'picture', 'video', 'iframe', 'object', 'input'].includes(tag)) say('element');
            for (const p of ['::before', '::after']) {
              const c = getComputedStyle(el, p).content;
              if (c !== 'none' && c !== 'normal') say(p + ' ' + c);
            }
            if (cs.backgroundImage !== 'none') say('background-image');
            if (cs.boxShadow !== 'none') say('box-shadow');
            if (cs.opacity !== '1') say('opacity');
            if (cs.transform !== 'none') say('transform');
            const own = [...el.childNodes].some(n => n.nodeType === 3 && n.data.trim());
            if (own && cs.fontStyle !== 'normal') say('font-style');
            if (cs.textDecorationLine !== 'none') say('text-decoration');
            if (['TopLeft', 'TopRight', 'BottomLeft', 'BottomRight'].some(c => cs['border' + c + 'Radius'] !== '0px')) say('border-radius');
            if (['Top', 'Right', 'Bottom', 'Left'].some(s => !['none', 'solid'].includes(cs['border' + s + 'Style']))) say('border-style');
          }
          return out;
        }""")
        assert problems == []
    finally:
        _screen(page)


def test_the_one_pager_falls_back_to_the_print_dialog(page):
    _open(page)
    page.evaluate("() => { window.printed = false; window.print = () => { window.printed = true; };"
                  " window.CplanPdf.fromElements = () => { throw new Error('no writer'); }; }")
    page.click("#onepager")
    try:
        assert page.evaluate("window.printed") is True
        assert page.evaluate("document.documentElement.classList.contains('onepager')")
    finally:
        _screen(page)
        page.reload()


def test_the_page_offers_the_one_pager_and_excel_but_no_print_button(page):
    _open(page)
    assert page.locator("#print").count() == 0
    assert page.locator("#onepager").is_visible() and page.locator("#xlsx").is_visible()


def test_a_filtered_event_parent_row_keeps_its_executives(page, tmp_path):
    _open(page)
    page.fill("#q", "Asia client forum press release")
    page.wait_for_timeout(300)
    _, wb = _download(page, tmp_path, "focus")
    ws = wb.active
    parent = next(r for r in range(FIRST, ws.max_row + 1) if ws.cell(r, 6).value == "Asia client forum 2026")
    assert ws.cell(parent, 4).value == "Head APAC"
    assert "filtered: 1 of 3 shown" in ws.cell(parent, 13).value
    assert ws.cell(parent, 1).value.day == 2


def test_an_empty_export_says_so(page, tmp_path):
    _open(page)
    page.fill("#q", "no such activity anywhere")
    page.wait_for_timeout(300)
    _, wb = _download(page, tmp_path, "all")
    assert wb.active.cell(FIRST, 6).value == "No activities match the current filters"


def test_the_excel_export_says_what_it_holds(page, tmp_path):
    _open(page)
    _, wb = _download(page, tmp_path, "focus")
    ws = wb.active
    assert ws["A1"].value == "Week Ahead · Week 49 · Mon 30 Nov – Sun 6 Dec"
    assert ws["A1"].font.b and ws["A1"].font.sz == 14
    assert ws["A2"].value == "Unfiltered: every GEB/GEB-1 activity in the horizon."
    # The page's own tile: 14 activities next week, supporting ones not counted.
    assert ws["A3"].value == ("Data as of Fri 27 Nov 2026 · generated Fri 27 Nov 2026, 07:00"
                              " · 14 activities, 1 event")
    assert ws.freeze_panes == f"B{FIRST}"
    assert ws.auto_filter.ref.startswith(f"A{HEAD}:")


def test_the_excel_export_prints_on_one_page_width(page, tmp_path):
    _open(page)
    _, wb = _download(page, tmp_path, "all")
    ws = wb.active
    assert ws.page_setup.orientation == "landscape"
    assert ws.page_setup.paperSize == 9
    assert ws.sheet_properties.pageSetUpPr.fitToPage
    assert ws.page_setup.fitToWidth == 1 and ws.page_setup.fitToHeight == 0
    assert ws.print_title_rows == f"${HEAD}:${HEAD}"
    assert "Weeks 49–52" in ws.oddFooter.left.text
    assert "&P" in ws.oddFooter.right.text


def test_long_text_wraps_instead_of_being_cut_off(page, tmp_path):
    _open(page)
    _, wb = _download(page, tmp_path, "focus")
    ws = wb.active
    header = [c.value for c in ws[HEAD]]
    for name in ("Executives", "Activity", "Lead team", "Event / series"):
        assert ws.cell(FIRST, header.index(name) + 1).alignment.wrap_text, name
    assert not ws.cell(FIRST, header.index("Tracking ID") + 1).alignment.wrap_text


# --- the calendar tab --------------------------------------------------------

def _cal(page):
    _open(page)
    page.click("#tab-cal")


def test_the_calendar_tab_replaces_the_list(page):
    _open(page)
    assert page.is_visible("#v-list") and not page.is_visible("#v-cal")
    page.click("#tab-cal")
    assert page.is_visible("#v-cal") and not page.is_visible("#v-list")
    assert page.get_attribute("#tab-cal", "aria-selected") == "true"
    page.click("#tab-list")
    assert page.is_visible("#v-list") and not page.is_visible("#v-cal")
    assert page.messages == []


def test_the_calendar_follows_a_filter(page):
    _cal(page)
    before = page.locator(".cal-exec:visible").count()
    _pick(page, "type", "External")
    assert page.locator('.pcell.int:visible').count() == 0
    assert page.locator(".cal-exec:visible").count() < before
    assert page.locator('#cal thead th[data-day="2026-11-30"] small').inner_text() == "1 activity"
    _clear(page)
    assert page.locator(".cal-exec:visible").count() == before


def test_the_calendar_follows_the_executive_filter(page):
    _cal(page)
    _pick(page, "person", "Group CEO")
    assert page.locator(".cal-exec:visible").count() == 1
    assert page.locator(".grp:visible").count() == 1


def test_a_filter_with_no_match_says_so_in_the_calendar(page):
    _cal(page)
    page.fill("#q", "no such activity anywhere")
    page.wait_for_timeout(300)
    assert page.locator(".cal-exec:visible").count() == 0
    assert page.is_visible("#cal-nomatch")


def test_a_calendar_cell_opens_the_drawer_and_steps_through_the_calendar(page):
    _cal(page)
    page.locator(".pcell:visible").first.click()
    assert page.is_visible("#drawer.on")
    first = page.inner_text("#dr-title")
    page.click("#dr-next")
    assert page.inner_text("#dr-title") != first
    page.keyboard.press("Escape")


def test_later_activities_collapse_to_one_and_expand(page):
    _cal(page)
    ceo = page.locator('.cal-exec[data-exec="Group CEO"]')
    assert ceo.locator(".later-item:visible").count() == 1
    ceo.locator(".later-more").click()
    assert ceo.locator(".later-item:visible").count() > 1
    ceo.locator(".later-more").click()
    assert ceo.locator(".later-item:visible").count() == 1


def test_the_one_pager_prints_the_same_sheet_from_the_calendar(page):
    _cal(page)
    _onepager(page, opened=False)
    try:
        assert _shown(page, "#op-sheet") == 1 and _shown(page, "#v-cal") == 0
        assert _shown(page, ".op-card") == 14
    finally:
        _screen(page)


# --- the agent's tool writes the page's workbook --------------------------------

def _apply(page, setup):
    if setup is None:
        return
    kind, target, value = setup
    if kind == "pick":
        _pick(page, target, value)
    else:
        page.fill(target, value)
    page.wait_for_timeout(300)


def _parts(path):
    import zipfile
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


@pytest.mark.parametrize("period,setup,filters", [
    ("focus", None, {}),
    ("all", None, {}),
    ("all", ("pick", "person", "Group CFO"), {"executive": "Group CFO"}),
    ("all", ("pick", "pri", "1"), {"priority": [1]}),
    ("all", ("pick", "lvl", "GEB-1"), {"level": ["GEB-1"]}),
    ("focus", ("fill", "#q", "Asia client forum press release"),
     {"search": "Asia client forum press release"}),
    ("all", ("fill", "#q", "no such activity anywhere"), {"search": "no such activity anywhere"}),
], ids=["focus", "all", "executive", "priority", "level", "search-cuts-event", "no-match"])
def test_the_agent_writes_the_pages_workbook(page, tmp_path, period, setup, filters):
    import json
    from datetime import date

    from pipeline.report import week_ahead_data
    from pipeline.report import week_ahead_tool as tool

    _open(page)
    _apply(page, setup)
    name, _ = _download(page, tmp_path, period)
    sample = json.loads((GOLDEN.parent / "coming-up.sample.json").read_text(encoding="utf-8"))
    week_ahead_data.write_csv(sample, tmp_path / "10-week-ahead.csv")
    mine = tool.workbook(tool.load(tmp_path / "10-week-ahead.csv"), today=date(2026, 11, 27),
                         period=period, out_dir=tmp_path / "agent", **filters)
    assert Path(mine).name == name
    assert _parts(tmp_path / name) == _parts(mine)
