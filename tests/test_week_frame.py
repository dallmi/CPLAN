"""The week frame: the one rule for which weeks the Week Ahead covers.

The page and the agent's tool both import it, and the tool runs in a sandbox
with nothing but the standard library -- so the module may import nothing else.
"""

import ast
from datetime import date
from pathlib import Path

from pipeline.report import coming_up, coming_up_render, week_frame


def test_it_imports_only_the_standard_library():
    tree = ast.parse(Path(week_frame.__file__).read_text(encoding="utf-8"))
    roots = {alias.name.split(".")[0] for node in ast.walk(tree)
             if isinstance(node, ast.Import) for alias in node.names}
    roots |= {node.module.split(".")[0] for node in ast.walk(tree)
              if isinstance(node, ast.ImportFrom) and node.module}
    assert roots <= {"dataclasses", "datetime", "__future__"}


def test_the_page_and_the_frame_share_one_rule():
    assert coming_up.focus_window is week_frame.focus_window
    assert coming_up_render.STALE_EXPORT_DAYS == week_frame.STALE_EXPORT_DAYS == 3
    assert coming_up_render.weekday_day_month is week_frame.weekday_day_month


def test_friday_looks_at_next_week_and_wednesday_at_the_rest_of_this_one():
    assert week_frame.focus_window(date(2026, 11, 27)).start == date(2026, 11, 30)
    assert week_frame.focus_window(date(2026, 12, 2)).start == date(2026, 12, 2)


def test_labels():
    assert week_frame.weekday_day_month(date(2026, 11, 30)) == "Mon 30 Nov"
    assert week_frame.day_month(date(2026, 12, 6)) == "6 Dec"
