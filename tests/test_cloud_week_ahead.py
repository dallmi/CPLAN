"""The Office Script writes the page the Python pipeline writes, byte for byte."""

import html
import json
import random
import re
from datetime import datetime, timedelta

import pytest

from pipeline.scripts import build_cloud_week_ahead as generator
from tests.cloud_week_ahead_fixtures import (
    MEMBERS, NAMES, NODE, PACKS, PAGE, SCRIPT, ZURICH, call, cloud_page, exports, python_page, run_calls)

pytestmark = pytest.mark.skipif(NODE is None, reason="node runs the Office Script")

# Wednesday and Friday (the focus moves), both clock changes, a year end, stale exports.
MOMENTS = [datetime(2026, 12, 16, 7, 31), datetime(2026, 3, 27, 7, 31), datetime(2026, 10, 23, 7, 31),
           datetime(2026, 12, 30, 7, 31), datetime(2027, 1, 1, 0, 5), datetime(2026, 6, 14, 23, 59)]


@pytest.mark.parametrize("seed", range(12))
def test_both_versions_write_the_same_page(seed, tmp_path, monkeypatch):
    now = MOMENTS[seed % len(MOMENTS)].replace(tzinfo=ZURICH)
    exported = (now - timedelta(days=seed % 6)).replace(hour=12)
    files = exports(seed, now.date())
    members = MEMBERS if seed % 3 else None
    expected = python_page(files, now, exported, tmp_path, monkeypatch, members)
    page = cloud_page(files, now, exported, members, slice_size=150_000)["html"]
    assert page == expected
    assert page.count('class="') > 500


@pytest.mark.parametrize("seed", range(3))
def test_rows_changed_at_the_same_moment_keep_one_order(seed, tmp_path, monkeypatch):
    """A bulk edit gives many rows one time stamp; both versions then keep the order of the export."""
    now = MOMENTS[0].replace(tzinfo=ZURICH)
    files = exports(seed, now.date(), bulk_edit=True)
    expected = python_page(files, now, now, tmp_path, monkeypatch, MEMBERS)
    assert cloud_page(files, now, now, MEMBERS, slice_size=150_000)["html"] == expected


def test_a_changed_rule_would_be_noticed(tmp_path, monkeypatch):
    """The comparison above can fail: one limit changed in the script changes the page."""
    now = MOMENTS[0].replace(tzinfo=ZURICH)
    files = exports(1, now.date())
    changed = tmp_path / "changed.ts"
    text = SCRIPT.read_text(encoding="utf-8")
    assert text.count('"shortNoticeDays": 7') == 1
    changed.write_text(text.replace('"shortNoticeDays": 7', '"shortNoticeDays": 8'), encoding="utf-8")
    monkeypatch.setattr("tests.cloud_week_ahead_fixtures.run_calls",
                        lambda calls: run_calls(calls, script=changed))
    page = cloud_page(files, now, now, MEMBERS, slice_size=500_000)["html"]
    assert page != python_page(files, now, now, tmp_path / "py", monkeypatch, MEMBERS)


def test_the_size_of_a_slice_does_not_matter():
    now = MOMENTS[0].replace(tzinfo=ZURICH)
    files = exports(2, now.date(), rows=24)
    pages = {cloud_page(files, now, now, MEMBERS, slice_size=size)["html"] for size in (3_001, 7_777, 10**6)}
    assert len(pages) == 1


def test_hidden_rows_leave_nothing_behind():
    now = MOMENTS[0].replace(tzinfo=ZURICH)
    files = exports(1, now.date(), rows=30)
    text = files[NAMES["internal"]]
    header, rest = text.split("\n", 1)
    delimiter = ";" if header.count('";"') else ","
    columns = [c.strip('"\r\ufeff') for c in header.split(delimiter)]
    row = ["" for _ in columns]
    row[1], row[2] = "ZZ-9-1-1-EMI", "Secret project"
    row[columns.index("Start date")] = now.strftime("%d.%m.%Y")
    row[[i for i, c in enumerate(columns) if c.startswith("Hide")][0]] = "TRUE"
    files[NAMES["internal"]] = header + "\n" + delimiter.join(f'"{c}"' for c in row) + "\n" + rest
    answer = run_calls([{"workbook": None, "args": call(
        "reduce", now="2026-12-16T06:31:00Z", source="internal", text=files[NAMES["internal"]], last=True,
        state="", exportedAt="2026-12-16T06:00:00Z")}])[0]
    assert "Secret" not in json.dumps(answer) and "ZZ-9" not in json.dumps(answer)
    assert json.loads(answer["result"]["rows"])["hidden"] >= 1


def test_hidden_leadership_activities_are_counted_once():
    """Same rule as the pipeline: in these weeks, with an executive, and not visible elsewhere."""
    head = "Tracking ID,Title,Start date,BOD GEB,Hide from public\n"
    row = '{},x,{},"Placeholder, Anna",{}\n'.format
    internal = (row("A-1", "2026-12-17", "TRUE") + row("A-2", "2026-12-17", "TRUE") + row("A-3", "2025-01-01", "TRUE")
                + "A-4,x,2026-12-17,,TRUE\n" + row("A-5", "2026-12-17", "FALSE"))
    archive = row("A-1", "2026-12-17", "TRUE") + row("A-2", "2026-12-17", "FALSE")
    parts = [_reduce(head + text, source=source)["result"]["rows"] for source, text in
             (("internal", internal), ("external", row("B-1", "2026-12-17", "FALSE")), ("internal_archive", archive))]
    assert sum(len(json.loads(part)["hiddenRows"]) for part in parts) == 5
    assert "A-1" not in "".join(parts)
    page = run_calls([{"workbook": None, "args": call(
        "render", now="2026-12-16T06:31:00Z", text="[" + ",".join(parts) + "]", packs="",
        template=PAGE.read_text(encoding="utf-8"))}])[0]["result"]["html"]
    assert "1 GEB/GEB-1 activity in these weeks is excluded due to confidentiality." in page


def _reduce(text, **values):
    arguments = dict(now="2026-12-16T06:31:00Z", source="internal", text=text, last=True, state="",
                     exportedAt="2026-12-16T06:00:00Z")
    return run_calls([{"workbook": None, "args": call("reduce", **{**arguments, **values})}])[0]


def test_an_export_that_changed_shape_stops_the_run():
    assert "hide from public" in _reduce("Title,Start date\nA,2026-12-16\n")["error"]
    assert "incomplete" in _reduce('Title,Hide from public\n"A,FALSE\n')["error"]
    assert "longer than a slice" in _reduce("Title,Hide fr", last=False)["error"]
    assert "under 2 columns" in _reduce("Title,Hide from public\nA,FALSE,x\n")["error"]
    assert "empty" in _reduce("")["error"]


def test_a_page_is_never_built_from_half_an_export():
    good = _reduce("Title,Hide from public\nA,FALSE\n")["result"]["rows"]
    external = _reduce("Title,Hide from public\nB,FALSE\n", source="external")["result"]["rows"]
    half = _reduce("Title,Hide from public\nB,FALSE\nC", source="external", last=False)["result"]["rows"]

    def render(*parts):
        return run_calls([{"workbook": None, "args": call(
            "render", now="2026-12-16T06:31:00Z", text="[" + ",".join(parts) + "]", packs="", template="x")}])[0]["error"]
    assert "external: no export found" in render(good)
    assert "external: the export was not read to its end" in render(good, half)
    assert "template" in render(good, external)  # both complete: it gets as far as the template


def test_member_list_mistakes_stop_the_run():
    def probe(*rows):
        return run_calls([{"workbook": [list(r) for r in rows], "args": ["probe"]}])[0]
    assert "required" in probe(["mail", "name"], ["a@x", "B"])["error"]
    assert "unknown level" in probe(["email", "name", "level"], ["a@x", "B", "Board"])["error"]
    assert "another level" in probe(["email", "name", "level"], ["a@x", "B", "BoD"], ["a@x", "C", ""])["error"]
    assert "neither" in probe(["email", "name", "note"], ["", "", "who?"])["error"]
    assert "2 entries" in probe(["email", "name"], ["a@x", "B, C"], ["", ""], ["", "D"])["result"]["message"]


def test_the_probe_builds_a_small_page(tmp_path):
    for members in (None, MEMBERS):
        assert "Self-check passed (3). Converted: none." in run_calls([{"workbook": members, "args": ["probe"]}])[0]["result"]["message"]
    broken = tmp_path / "broken.ts"
    text = SCRIPT.read_text(encoding="utf-8")
    broken.write_text(text.replace("channel: strip(row.channel)", "channel: strip(row.start as unknown as string)"),
                      encoding="utf-8")
    error = run_calls([{"workbook": None, "args": ["probe"]}], script=broken)[0]["error"]
    assert "value.replace is not a function" in error and "buildData" in error


def test_messages_name_nobody():
    now = MOMENTS[0].replace(tzinfo=ZURICH)
    message = cloud_page(exports(1, now.date()), now, now, MEMBERS, slice_size=10**6)["message"]
    assert "Placeholder" not in message and "Pack " not in message


# ---------------------------------------------------------------- the generated files
def test_generated_files_are_current():
    for path, text in generator.outputs().items():
        assert path.read_bytes() == text.encode("utf-8"), \
            f"{path.name} is outdated: python -m pipeline.scripts.build_cloud_week_ahead"


def test_empty_cells_mean_what_pandas_says():
    from pandas._libs.parsers import STR_NA_VALUES
    assert set(generator.NA_VALUES) == set(STR_NA_VALUES)


def test_broken_json_is_told_from_whole_json_without_catching(tmp_path):
    """jsonEnd accepts exactly what JSON.parse accepts."""
    rng = random.Random(5)
    whole = ['[]', '{}', ' [ ] ', '[1,-0.5e+3,true,null]', '{"a":[{"b":"\\u00e4\\"x"}],"c":{}}',
             '[{"Claims":"i:0#.f|membership|a@x","DisplayName":"B, C"}]', '"x"', '[0]', '{"a" : 1 , "b":false}']
    texts = whole + ['[01]', '[1.]', '[,]', '[1,]', '{"a"}', '{a:1}', "['a']", '[NaN]', '["\\x"]', '["a\nb"]',
                     '', '[[', '[]]', '{"a":1,}', '[+1]', '[tru]', '\ufeff[]', '[1\u00a0]']
    for _ in range(6000):
        text = list(rng.choice(whole))
        for _ in range(rng.randint(1, 2)):
            at = rng.randrange(len(text) + 1)
            text[at:at + rng.randint(0, 1)] = rng.choice(['', *'[]{}",:\\ 01-.eunt'])
        texts.append("".join(text))
    script = tmp_path / "json.ts"
    script.write_text(SCRIPT.read_text(encoding="utf-8").replace(
        'if (mode === "probe") {', """if (mode === "json") {
    const all: string[] = JSON.parse(now);
    const wrong = all.filter((one) => {
      let good = true;
      try { JSON.parse(one); } catch (error) { good = false; }
      return (jsonEnd(one, 0) === one.length && one !== "") !== good;
    });
    return result(JSON.stringify([wrong, all.filter((one) => jsonEnd(one, 0) === one.length).length]));
  }
  if (mode === "probe") {""", 1), encoding="utf-8")
    wrong, accepted = json.loads(run_calls([{"workbook": None, "args": ["json", json.dumps(texts)]}],
                                           script=script)[0]["result"]["message"])
    assert wrong == [] and 500 < accepted < len(texts) - 500


def test_character_references_are_python_s():
    names = ["&amp;", "&nbsp;x", "&ampx", "&notit;", "&hellip;", "&#8364;", "&#x80;", "&#150;", "&#1;", "&zzz;",
             "&copy2", "&apos;", "&Auml", "&#55296;", "&#x1F680;"]
    rows = "".join(f'"{n}",2026-12-16,FALSE,n{i}\n' for i, n in enumerate(names))
    part = json.loads(_reduce("Activity,Start date,Hide from public,Tracking ID\n" + rows)["result"]["rows"])
    assert [entry["row"]["description"] for entry in part["rows"]] == [html.unescape(n).strip() for n in names]


def test_the_script_keeps_the_office_scripts_rules():
    text = SCRIPT.read_text(encoding="utf-8")
    assert text.isascii()
    version = re.match(r"// VERSION (\d+)\n", text).group(1)
    assert f"Self-check passed ({version})." in text  # the probe says which version ran
    code = re.sub(r"/\*.*?\*/|//[^\n]*", "", text, flags=re.S)
    code = re.sub(r"const TABLES: Tables = \{.*?\n\};", "", code, flags=re.S)
    for forbidden in (r":\s*any\b", r"\bas any\b", r"<any>", r"\beval\(", r"\bfetch\(", r"\bIntl\b", r"\bconsole\b",
                      r"TextEncoder", r"\bfunction\*", r"toLocale", r"\?\?=", r"^import\b", r"^export\b"):
        assert not re.search(forbidden, code, flags=re.M), forbidden
    # What makes Excel convert a function to asynchronous code, which can lose its value.
    assert "catch" not in re.sub(r"^function main\(.*?^\}", "", code, flags=re.S | re.M)
    assert not re.findall(r"\w+\??: \([^)]*\) =>", code)
    callbacks = re.findall(r"\.(?:map|filter|some|every|forEach|reduce|sort|find)\(([^)=]{0,40})", code)
    assert callbacks and not [c for c in callbacks if re.match(r"\s*(?:function|[A-Za-z_.]+\s*$)", c)]
