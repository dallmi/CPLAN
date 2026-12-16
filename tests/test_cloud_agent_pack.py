"""The agent's data files from the cloud flow are the files the Python pipeline writes.

The whole flow runs in the simulator, with stand-in connectors and the real Office
Script, so the joining of 05 in the flow is compared too. Not proven here: that Power
Automate accepts the definition (pipeline/cloud/AGENT_PACK.md).
"""

import argparse
import base64
import csv
import io
import json
import re
from datetime import datetime, timedelta, timezone

import pytest

from pipeline.report import agent_pack, week_ahead_data
from pipeline.scripts import build_cloud_agent_pack as generator
from pipeline.scripts import prepare_agent_flow as prepare
from pipeline.scripts import report_coming_up
from pipeline.scripts.report_calendar import CONFIG, resolve_scope
from tests import cloud_week_ahead_fixtures as fixtures
from tests.cloud_week_ahead_fixtures import MEMBERS, NAMES, NODE, PACKS, ZURICH, exports, run_calls
from tests.flow_simulator import ConnectorError, RunFailed, Simulator
from tests.test_cloud_flow import ADDRESS, LIST_VIEW, RUN_VIEW, walk
from tests.test_cloud_week_ahead import MOMENTS

needs_node = pytest.mark.skipif(NODE is None, reason="node runs the Office Script")
ORDER = ("mode", "now", "source", "text", "last", "state", "context", "exportedAt")
SETTINGS = {**prepare.base.parse_folder_address(ADDRESS), **prepare.base.parse_input_folder(LIST_VIEW),
            "agent_script": prepare.base.parse_run_script(RUN_VIEW)["run_script"]}
TEST_FOLDER = "/Shared Documents/CPLAN/cloud/agent-test"
NOW = MOMENTS[0].replace(tzinfo=ZURICH)
# Files whose row order follows the source's last change, which ties can leave open.
UNORDERED = {agent_pack.ACTIVITIES_CSV_NAME, agent_pack.PACKS_CSV_NAME}


def definition(live=False, slice_size=150_000):
    return prepare.fill(generator.FLOW.read_text(encoding="utf-8"), SETTINGS, live, slice_size)


class Tenant:
    def __init__(self, files, written, members=MEMBERS, existing=()):
        self.files = [{"Id": f"id:{n}", "Name": n, "IsFolder": False, "text": t,
                       "LastModified": written.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
                      for n, t in files.items()]
        self.members, self.pages, self.messages, self.written = members, dict(existing), [], []
        self.largest = {}

    def __call__(self, operation, p):
        if operation == "ListFolderV2":
            return {"value": [{k: v for k, v in f.items() if k != "text"} for f in self.files]}
        if operation == "GetFileContent":
            if not p["id"]:
                raise ConnectorError("no file")
            text = next(f["text"] for f in self.files if f["Id"] == p["id"])
            return {"$content": base64.b64encode(text.encode("utf-8")).decode()}
        if operation == "RunScriptProd":
            given = {k.split("/")[1]: v for k, v in p.items() if k.startswith("ScriptParameters/")}
            assert set(given) == set(ORDER) and "" not in (given["text"], given["context"])
            answer = run_calls([{"workbook": self.members, "args": [given[name] for name in ORDER]}],
                               script=generator.SCRIPT)[0]
            if "error" in answer:
                raise ConnectorError(answer["error"])
            size = max(len(json.dumps(x, ensure_ascii=False).encode()) for x in (p, answer))
            self.largest[given["mode"]] = max(size, self.largest.get(given["mode"], 0))
            assert size < 5_000_000, given["mode"]
            self.messages.append(answer["result"]["message"])
            return {"result": answer["result"]}
        if operation == "GetFileMetadataByPath":
            if p["path"] not in self.pages:
                raise ConnectorError(404)
            return {"Id": p["path"]}
        path = p["id"] if operation == "UpdateFile" else p["folderPath"] + "/" + p["name"]
        assert operation == ("UpdateFile" if path in self.pages else "CreateFile")
        self.pages[path] = p["body"]
        self.written.append(path.rsplit("/", 1)[1])
        return {}


def cloud_files(files, now, written, members=MEMBERS, slice_size=150_000):
    tenant = Tenant(files, written, members)
    Simulator(definition(slice_size=slice_size), tenant, now).run()
    assert all(path.startswith(TEST_FOLDER + "/") for path in tenant.pages)
    return {path.rsplit("/", 1)[1]: text for path, text in tenant.pages.items()}, tenant


def python_files(files, now, written, directory, monkeypatch, members=MEMBERS):
    """The same ten files from the pipeline, as it writes them on Windows."""
    fixtures.python_page(files, now, written, directory, monkeypatch, members)  # writes the exports, sets the clock
    listed = str(directory / "members.csv") if members else None
    args = argparse.Namespace(input_dir=str(directory), geb_members=listed)
    scope, config = resolve_scope(args, agent_pack.pack_config(CONFIG), unbounded_by_design=True)
    built = agent_pack.pack_files(scope, config, generated=now.date(), report_config=CONFIG)
    data = report_coming_up.page_data(today=now.date(), input_dir=directory, geb_members=listed)
    built[agent_pack.WEEK_AHEAD_CSV_NAME] = week_ahead_data.csv_text(data)[0]
    return {name: text if name.endswith(".csv") else text.replace("\n", "\r\n") for name, text in built.items()}


def comparable(name, text):
    if name not in UNORDERED:
        return text
    rows = list(csv.reader(io.StringIO(text, newline="")))
    return rows[:1] + sorted(rows[1:])


@needs_node
@pytest.mark.parametrize("seed", [1, 2, 4, 5, 6, 8, 9, 10])
def test_both_versions_write_the_same_files(seed, tmp_path, monkeypatch):
    now = MOMENTS[seed % len(MOMENTS)].replace(tzinfo=ZURICH)
    written = (now - timedelta(days=seed % 6)).replace(hour=12)
    files = exports(seed, now.date())
    members = None if seed % 3 == 0 else MEMBERS if seed % 3 == 1 else [
        MEMBERS[0], *(row[:2] + [""] for row in MEMBERS[1:])]
    expected = python_files(files, now, written, tmp_path, monkeypatch, members)
    actual, _ = cloud_files(files, now, written, members)
    assert sorted(actual) == sorted(expected) and len(actual) == 10
    for name in sorted(expected):
        assert comparable(name, actual[name]) == comparable(name, expected[name]), name
    assert len(expected[agent_pack.ACTIVITIES_CSV_NAME]) > 50_000


@needs_node
def test_the_size_of_a_slice_does_not_matter():
    files = exports(2, NOW.date(), rows=30)
    assert cloud_files(files, NOW, NOW, slice_size=6_000)[0] == cloud_files(files, NOW, NOW, slice_size=10**6)[0]


@needs_node
def test_a_changed_rule_would_be_noticed(tmp_path, monkeypatch):
    changed = tmp_path / "changed.ts"
    text = generator.SCRIPT.read_text(encoding="utf-8")
    assert text.count('"maxListedWeeks": 12') == 1
    changed.write_text(text.replace('"maxListedWeeks": 12', '"maxListedWeeks": 2'), encoding="utf-8")
    files = exports(1, NOW.date(), rows=40)
    before = cloud_files(files, NOW, NOW)[0]
    monkeypatch.setattr(generator, "SCRIPT", changed)
    after = cloud_files(files, NOW, NOW)[0]
    assert [name for name in before if before[name] != after[name]] == [agent_pack.ACTIVITIES_CSV_NAME]


@needs_node
def test_the_summary_is_written_last_and_files_are_replaced():
    existing = {f"{TEST_FOLDER}/{agent_pack.CALENDAR_NAME}": "yesterday"}
    tenant = Tenant(exports(1, NOW.date(), rows=20), NOW, existing=existing)
    Simulator(definition(), tenant, NOW).run()
    assert tenant.written[-1] == agent_pack.SUMMARY_NAME and len(tenant.pages) == 10
    assert tenant.pages[f"{TEST_FOLDER}/{agent_pack.CALENDAR_NAME}"].startswith("block,value")


@needs_node
@pytest.mark.parametrize("missing, reason", [("internal", "internal: no export"), ("external", "external: no export"),
                                             (PACKS, "Get_packs"), ("external_archive", None)])
def test_a_missing_export_writes_nothing_or_is_named(missing, reason):
    files = exports(1, NOW.date(), rows=20)
    files.pop(NAMES.get(missing, missing))
    tenant = Tenant(files, NOW)
    if reason is None:
        Simulator(definition(), tenant, NOW).run()
        assert "WARNING" in tenant.messages[0] and len(tenant.pages) == 10
        return
    with pytest.raises(RunFailed, match=reason):
        Simulator(definition(), tenant, NOW).run()
    assert tenant.pages == {}


@needs_node
def test_half_an_export_writes_nothing():
    flow = definition(slice_size=6_000)
    until = next(action for name, action, _ in walk(flow["definition"]["actions"]) if name == "Until_read")
    until["limit"]["count"] = 2
    tenant = Tenant(exports(1, NOW.date(), rows=60), NOW)
    with pytest.raises(RunFailed, match="not read to its end"):
        Simulator(flow, tenant, NOW).run()
    assert tenant.pages == {}


@needs_node
def test_hidden_rows_leave_nothing_behind():
    files = exports(1, NOW.date(), rows=12)
    name = NAMES["internal"]
    header, rest = files[name].split("\n", 1)
    delimiter = ";" if header.count('";"') else ","
    columns = [c.strip('"\r﻿') for c in header.split(delimiter)]
    row = ["" for _ in columns]
    row[1], row[2], row[columns.index("Start date")] = "ZZ-9-1-1-EMI", "Secret project", "17.12.2026"
    row[[i for i, c in enumerate(columns) if c.startswith("Hide")][0]] = "TRUE"
    files[name] = header + "\n" + delimiter.join(f'"{c}"' for c in row) + "\n" + rest
    simulator = Simulator(definition(), Tenant(files, NOW), NOW)
    simulator.run()
    kept = json.dumps([simulator.variables[v] for v in ("Index", "Week", "Lines", "Activities")]) + json.dumps(
        simulator.connector.pages)
    assert "Secret" not in kept and "ZZ-9" not in kept


@needs_node
def test_the_probe_runs_every_step_and_messages_name_nobody():
    message = run_calls([{"workbook": MEMBERS, "args": ["probe"]}], script=generator.SCRIPT)[0]["result"]["message"]
    version = re.match(r"// VERSION (\d+) \(agent pack\)\n", generator.SCRIPT.read_text(encoding="utf-8")).group(1)
    assert f"Self-check passed ({version}). Converted: none." in message
    _, tenant = cloud_files(exports(1, NOW.date(), rows=20), NOW, NOW)
    assert "Placeholder" not in "".join(tenant.messages)


# ---------------------------------------------------------------- the generated files
def test_generated_files_are_current():
    for path, text in generator.outputs().items():
        assert path.read_bytes() == text.encode("utf-8"), \
            f"{path.name} is outdated: python -m pipeline.scripts.build_cloud_agent_pack"


def test_the_script_keeps_the_office_scripts_rules():
    text = generator.SCRIPT.read_text(encoding="utf-8")
    assert text.isascii()
    code = re.sub(r"/\*.*?\*/|//[^\n]*", "", text, flags=re.S)
    code = re.sub(r"const (?:TABLES|AGENT): \w+ = \{.*?\n\};", "", code, flags=re.S)
    for forbidden in (r":\s*any\b", r"\bas any\b", r"<any>", r"\beval\(", r"\bfetch\(", r"\bIntl\b", r"\bconsole\b",
                      r"TextEncoder", r"\bfunction\*", r"toLocale", r"\?\?=", r"^import\b", r"^export\b"):
        assert not re.search(forbidden, code, flags=re.M), forbidden
    assert "catch" not in re.sub(r"^function main\(.*?^\}", "", code, flags=re.S | re.M)
    assert not re.findall(r"\w+\??: \([^)]*\) =>", code)
    callbacks = re.findall(r"\.(?:map|filter|some|every|forEach|reduce|sort|find)\(([^)=]{0,40})", code)
    assert callbacks and not [c for c in callbacks if re.match(r"\s*(?:function|[A-Za-z_.]+\s*$)", c)]
    assert len(re.findall(r"^function main\(", code, flags=re.M)) == 1


def test_the_definition_has_the_shape_the_factory_accepts():
    flow = definition()
    actions = list(walk(flow["definition"]["actions"]))
    names = [name for name, _, _ in actions]
    assert len(names) == len(set(names))
    for name, action, scope in actions:
        assert set(action.get("runAfter", {})) <= set(scope), name
        if action["type"] == "InitializeVariable":
            assert scope is flow["definition"]["actions"], name
        if action["type"] == "OpenApiConnection":
            assert "authentication" not in action["inputs"]
    text = json.dumps(flow)
    assert set(re.findall(r"(?:body|outputs|items)\('([^']+)'\)", text)) <= set(names)
    assert max(len(s) for s in re.findall(r'"@[^"]*"', text)) < 8192
    assert text.isascii()
    assert "sharepoint.com" not in generator.FLOW.read_text(encoding="utf-8")


def test_only_the_live_flow_touches_the_agent():
    test, live = json.dumps(definition()), json.dumps(definition(live=True))
    assert "CPLAN/agent" not in test and TEST_FOLDER in test
    assert "/Shared Documents/CPLAN/agent" in live and "agent-test" not in live
    assert definition()["displayName"].endswith("(test)")


# ---------------------------------------------------------------- the launcher's script
def test_only_the_new_script_is_asked_for(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({k: v for k, v in SETTINGS.items() if k != "agent_script"} | {"run_script": {}}))
    clipboard = iter([LIST_VIEW, RUN_VIEW])
    settings = prepare.ask_settings(path, ask=lambda _text: None, read=lambda: next(clipboard))
    assert settings["agent_script"] == SETTINGS["agent_script"]
    assert prepare.ask_settings(path, read=lambda: pytest.fail("asked again")) == settings


def test_compare_names_the_files_that_differ(tmp_path):
    live, cloud = tmp_path / "agent", tmp_path / "agent-test"
    for folder in (live, cloud):
        folder.mkdir()
        for name in prepare.FILES:
            (folder / name).write_bytes(b"a\r\n1\r\n2\r\n")
    (live / agent_pack.SUMMARY_NAME).write_bytes(b"Data as of 2026-12-16 (x)\r\n")
    (cloud / agent_pack.SUMMARY_NAME).write_bytes(b"Data as of 2026-12-16 (x)\n")
    (cloud / agent_pack.ACTIVITIES_CSV_NAME).write_bytes(b"a\r\n2\r\n1\r\n")
    assert prepare.compare(live, cloud) == []
    (cloud / agent_pack.CALENDAR_NAME).write_bytes(b"a\r\n1\r\n3\r\n")
    (cloud / agent_pack.PACKS_CSV_NAME).unlink()
    assert len(prepare.compare(live, cloud)) == 2
    (cloud / agent_pack.SUMMARY_NAME).write_bytes(b"Data as of 2026-12-17 (x)\n")
    assert "Nicht vergleichbar" in prepare.compare(live, cloud)[0]
