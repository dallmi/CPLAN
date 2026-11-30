"""The bundled Week Ahead tool answers exactly as the repository's modules do.

Executed the way the sandbox executes it -- `exec` over the text, in a bare
directory holding nothing but the knowledge files -- and compared with the
modules: the same table text, the same workbook bytes.
"""

import ast
import json
from datetime import date
from pathlib import Path

import pytest

from pipeline.report import week_ahead_bundle, week_ahead_data
from pipeline.report import week_ahead_tool as tool

SAMPLE = json.loads((Path(__file__).resolve().parents[1] / "pipeline" / "dashboard"
                     / "coming-up.sample.json").read_text(encoding="utf-8"))
FRIDAY = date(2026, 11, 27)


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    (tmp_path / week_ahead_bundle.BUNDLE_NAME).write_text(week_ahead_bundle.build(),
                                                          encoding="utf-8")
    week_ahead_data.write_csv(SAMPLE, tmp_path / "10-week-ahead.csv")
    monkeypatch.chdir(tmp_path)
    src = Path(week_ahead_bundle.BUNDLE_NAME).read_text(encoding="utf-8")
    namespace = {"__name__": "week_ahead_tool"}
    exec(compile(src, week_ahead_bundle.BUNDLE_NAME, "exec"), namespace)
    return namespace


def test_the_bundle_carries_no_repository_imports():
    assert "from pipeline" not in week_ahead_bundle.build()
    assert "import pipeline" not in week_ahead_bundle.build()


def test_the_bundle_imports_only_the_standard_library():
    import sys
    tree = ast.parse(week_ahead_bundle.build())
    roots = {alias.name.split(".")[0] for node in ast.walk(tree)
             if isinstance(node, ast.Import) for alias in node.names}
    roots |= {node.module.split(".")[0] for node in ast.walk(tree)
              if isinstance(node, ast.ImportFrom) and node.module}
    assert roots <= set(sys.stdlib_module_names), roots - set(sys.stdlib_module_names)


@pytest.mark.parametrize("filters", [
    {}, {"executive": "Group CFO", "period": "all"},
    {"search": "Asia client forum press release"},
    {"type": ["External"], "reach_min": "> 100k", "period": "all"},
])
def test_the_bundle_and_the_modules_agree(sandbox, tmp_path, filters):
    pack = tool.load(tmp_path / "10-week-ahead.csv")
    assert sandbox["table"](today=FRIDAY, **filters) == tool.table(pack, today=FRIDAY, **filters)
    theirs = sandbox["workbook"](today=FRIDAY, out_dir=str(tmp_path / "bundle"), **filters)
    mine = tool.workbook(pack, today=FRIDAY, out_dir=tmp_path / "modules", **filters)
    assert Path(theirs).read_bytes() == Path(mine).read_bytes()


def test_errors_reach_the_agent_unchanged(sandbox):
    with pytest.raises(ValueError, match="Group CFO"):
        sandbox["table"](today=FRIDAY, executive="CFO")


def test_no_name_is_defined_in_two_sources():
    # One flat file: a name defined twice silently means the later one, and
    # the helper namespaces would then hold the tool's version.
    seen = {}
    for name in week_ahead_bundle.SOURCES:
        source = (week_ahead_bundle.REPORT_DIR / name).read_text(encoding="utf-8")
        for top in week_ahead_bundle._top_level_names(source):
            assert top not in seen, f"{top} in both {seen.get(top)} and {name}"
            seen[top] = name
