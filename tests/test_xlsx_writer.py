"""The Python workbook writer writes the bytes the browser's writer writes.

The Week Ahead page builds its Excel file in the browser with
`pipeline/studio/xlsx.js`; the agent's sandbox has no browser and builds the
same file with `pipeline/report/xlsx_writer.py`. Both archives are stored, not
compressed, with a fixed date, so "the same workbook" can be checked as the
same bytes -- any drift in a style, an element or its order shows up here.

Skipped where node is not installed.
"""

import base64
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from pipeline.report import xlsx_writer

REPO = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

CASES = [
    dict(columns=[{"header": "A"}], rows=[{"cells": ["x"]}]),
    dict(columns=[{"header": "Date"}, {"header": "Stamp"}],
         rows=[{"cells": [{"date": "2026-11-30", "dateOnly": True},
                          {"date": "2026-11-30T09:15:00"}]}]),
    dict(sheet_name="Coming up", title=["T", "Unfiltered", "Data as of"],
         columns=[{"header": "Activity", "width": 32, "wrap": True},
                  {"header": "Data %", "width": 7}],
         rows=[{"cells": ["Investor Day", ""], "bold": True},
               {"cells": ["  Keynote", 100], "level": 1}],
         print={"landscape": True, "fitToWidth": True, "footer": "CPLAN & Week Ahead"}),
    dict(columns=[{"header": "A"}],
         rows=[{"cells": ["p"], "bold": True}, {"cells": ["c"], "level": 1}],
         collapsed=True),
    dict(columns=[{"header": "A"}], rows=[{"cells": ['Q3 <results> & "review" \x01']}]),
    dict(sheet_name="x" * 60, columns=[{"header": "A"}], rows=[]),
    dict(sheet_name="It's", columns=[{"header": "A"}], rows=[{"cells": [1.5, -2, 0]}],
         title=["Only a title"], print={"landscape": False, "fitToWidth": False}),
]

_NODE_SCRIPT = """
const xlsx = require(process.argv[1]);
const opts = JSON.parse(process.argv[2]);
(async () => {
  const blob = xlsx.build(opts);
  process.stdout.write(Buffer.from(await blob.arrayBuffer()).toString('base64'));
})();
"""


def _node_build(case):
    if NODE is None:
        pytest.skip("node is not installed")
    opts = dict(case)
    if "sheet_name" in opts:
        opts["sheetName"] = opts.pop("sheet_name")
    out = subprocess.run(
        [NODE, "-e", _NODE_SCRIPT, str(REPO / "pipeline" / "studio" / "xlsx.js"),
         json.dumps(opts)],
        check=True, capture_output=True, text=True)
    return base64.b64decode(out.stdout)


@pytest.mark.parametrize("case", CASES, ids=range(len(CASES)))
def test_python_writes_the_bytes_javascript_writes(case):
    assert xlsx_writer.build(**case) == _node_build(case)


def test_column_names_keep_going_past_z():
    assert [xlsx_writer.column_name(i) for i in (0, 25, 26, 51, 52)] == ["A", "Z", "AA", "AZ", "BA"]
