"""The coming-up board's script, driven in a real browser.

Skipped where Playwright or its browser is not installed. The page is the
committed golden file, so this exercises exactly what ships.
"""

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
    page.goto(GOLDEN.as_uri())
    page.messages.clear()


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


def test_a_chip_filters_rows_tiles_and_counts(page):
    _open(page)
    page.click('.chip[data-value="External"]')
    visible = page.eval_on_selector_all(".row", "rs => rs.filter(r => !r.hidden).map(r => r.dataset.type)")
    assert visible and set(visible) == {"External"}
    assert page.text_content('[data-tile="internal"]') == "0"
    assert page.locator("#reset:not([hidden])").count() == 1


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
