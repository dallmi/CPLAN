"""The agent's Week Ahead tool, as one file the sandbox can execute.

The same arrangement as `board_bundle`: the sandbox reads knowledge files from
`/mnt/data` and runs Python, so the tool ships as code rather than as rules for
writing a table. Assembled from the repository's modules on every agent-pack
run, never hand-copied -- `tests/test_week_ahead_bundle.py` executes the bundle
in a bare directory and holds its table and its workbook to the modules'.

The tool calls its two helpers as modules (`week_frame.focus_window`,
`xlsx_writer.build`). In one flat file there are no modules, so after the
sources the bundler binds each helper's top-level names into a namespace of
the same name. The tool's own code is not rewritten.
"""

import ast
import re
from pathlib import Path

REPORT_DIR = Path(__file__).resolve().parent
HELPERS = ("week_frame", "xlsx_writer")
SOURCES = ("week_frame.py", "xlsx_writer.py", "week_ahead_tool.py")
BUNDLE_NAME = "week-ahead-tool.txt"

_REPO_IMPORT = re.compile(r"^from pipeline\.[^\n]*\n|^import pipeline[^\n]*\n", re.MULTILINE)


def _top_level_names(source):
    names = []
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.append(node.name)
        elif isinstance(node, ast.Assign):
            names += [t.id for t in node.targets if isinstance(t, ast.Name)]
    return names


def build(report_dir=None):
    """The bundle text: the helpers, the tool, then the helper namespaces."""
    root = Path(report_dir) if report_dir else REPORT_DIR
    parts = ['"""CPLAN Week Ahead tool, bundled for a sandbox.\n\n'
             "Assembled by pipeline/report/week_ahead_bundle.py from the modules the\n"
             "repository tests. Do not edit here -- edit there and rebuild.\n\n"
             "Use: table(executive=..., period='focus'|'all', ...) returns the chat\n"
             "answer; workbook(...) with the same filters writes the page's .xlsx and\n"
             "returns its path.\n"
             '"""\n']
    shims = ["\n# " + "-" * 70 + "\n# The helpers as namespaces, for the tool's module-qualified calls.\n"
             "# " + "-" * 70 + "\nimport types as _types\n"]
    for name in SOURCES:
        source = (root / name).read_text(encoding="utf-8")
        parts.append(f"\n# {'-' * 70}\n# {name}\n# {'-' * 70}\n")
        parts.append(_REPO_IMPORT.sub("", source))
        module = name[:-3]
        if module in HELPERS:
            members = ", ".join(f"{n}={n}" for n in _top_level_names(source))
            shims.append(f"{module} = _types.SimpleNamespace({members})\n")
    return "".join(parts + shims)


def write(path):
    Path(path).write_text(build(), encoding="utf-8")
