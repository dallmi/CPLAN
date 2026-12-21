"""The flow definition and the script that fills it.

The definition is run in a simulator with stand-in connectors and the real Office
Script, from the file list to the written page. Not proven here: that Power Automate
accepts it. pipeline/cloud/README.md lists what the first real run has to show.
"""

import base64
import json
import re
from datetime import datetime, timedelta, timezone

import pytest

from pipeline.scripts import build_cloud_week_ahead as generator
from pipeline.scripts import prepare_cloud_flow as prepare
from tests.cloud_week_ahead_fixtures import (
    MEMBERS, NAMES, NODE, PACKS, PAGE, ZURICH, call, exports, python_page, run_calls)
from tests.flow_simulator import ConnectorError, RunFailed, Simulator

NOW = datetime(2026, 12, 16, 7, 31, tzinfo=ZURICH)
ADDRESS = ("https://example.sharepoint.com/sites/Team/Shared%20Documents/Forms/AllItems.aspx"
           "?id=%2Fsites%2FTeam%2FShared%20Documents%2FCPLAN%2Fdashboard&viewid=1")


def code_view(connector, operation, parameters):
    return json.dumps({"type": "OpenApiConnection", "runAfter": {}, "inputs": {
        "parameters": parameters, "host": {
            "apiId": f"/providers/Microsoft.PowerApps/apis/{connector}",
            "connection": connector, "operationId": operation}}})


LIST_VIEW = code_view("shared_onedriveforbusiness", "ListFolderV2", {"id": "b!input"})
RUN_VIEW = code_view("shared_excelonlinebusiness", "RunScriptProd", {
    "source": "me", "drive": "b!drive", "file": "01FILE", "scriptId": "ms-officescript%3A%2F%2Fx",
    "ScriptParameters/mode": "probe"})
SETTINGS = {**prepare.parse_folder_address(ADDRESS), **prepare.parse_input_folder(LIST_VIEW),
            **prepare.parse_run_script(RUN_VIEW)}


def definition(name=prepare.TEST_PAGE, slice_size=100_000):
    return prepare.fill(generator.FLOW.read_text(encoding="utf-8"), SETTINGS, name, slice_size)


class Tenant:
    """OneDrive, SharePoint and Excel as far as the flow uses them."""

    def __init__(self, files, written=NOW - timedelta(minutes=20), pages=()):
        self.files = [{"Id": f"id:{n}", "Name": n, "IsFolder": False, "text": t,
                       "LastModified": written.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
                      for n, t in files.items()]
        self.pages, self.messages, self.calls, self.find_status = dict(pages), [], [], 404

    def __call__(self, operation, p):
        self.calls.append(operation)
        if operation == "ListFolderV2":
            assert p == {"id": "b!input"}
            return {"value": [{k: v for k, v in f.items() if k != "text"} for f in self.files]}
        if operation == "GetFileContent":
            text = next(f["text"] for f in self.files if f["Id"] == p["id"])
            return {"$content": base64.b64encode(text.encode("utf-8")).decode()}
        if operation == "GetFileContentByPath":
            assert p["dataset"] == "https://example.sharepoint.com/sites/Team"
            assert p["path"] == "/Shared Documents/CPLAN/cloud/week-ahead.page.html"
            return {"$content": base64.b64encode(PAGE.read_bytes()).decode()}
        if operation == "RunScriptProd":
            assert (p["source"], p["drive"], p["file"]) == ("me", "b!drive", "01FILE")
            assert len(json.dumps(p).encode()) < 5_000_000
            given = {k.split("/")[1]: v for k, v in p.items() if k.startswith("ScriptParameters/")}
            answer = run_calls([{"workbook": MEMBERS, "args": call(given.pop("mode"), **given)}])[0]
            if "error" in answer:
                raise ConnectorError(answer["error"])
            self.messages.append(answer["result"]["message"])
            return {"result": answer["result"]}
        if operation == "GetFileMetadataByPath":
            if p["path"] not in self.pages:
                raise ConnectorError(self.find_status)
            return {"Id": p["path"]}
        if operation == "UpdateFile":
            assert p["id"] in self.pages
            self.pages[p["id"]] = p["body"]
            return {}
        if operation == "CreateFile":
            self.pages[p["folderPath"] + "/" + p["name"]] = p["body"]
            return {}
        raise AssertionError(operation)


needs_node = pytest.mark.skipif(NODE is None, reason="node runs the Office Script")
CLOUD_PAGE = "/Shared Documents/CPLAN/dashboard/WeekAhead_cloud.html"


@needs_node
def test_the_flow_writes_the_page_the_pipeline_writes(tmp_path, monkeypatch):
    files = exports(1, NOW.date())
    tenant = Tenant(files)
    old = {"Id": "id:old", "Name": "InternalCommunicationActivities_old.csv", "IsFolder": False, "text": "broken",
           "LastModified": "2026-01-01T00:00:00Z"}
    other = {**old, "Id": "id:x", "Name": "geb-members.xlsx"}
    folder = {**old, "Id": "id:f", "Name": "ExternalCommunicationActivities.csv", "IsFolder": True,
              "LastModified": "2027-01-01T00:00:00Z"}
    tenant.files = [other, folder] + tenant.files + [old]
    Simulator(definition(), tenant, NOW).run()
    expected = python_page(files, NOW, NOW - timedelta(minutes=20), tmp_path, monkeypatch, MEMBERS)
    assert tenant.pages == {CLOUD_PAGE: expected}
    assert tenant.calls.count("RunScriptProd") > 6  # really read in slices


@needs_node
def test_the_next_day_updates_the_same_file():
    tenant = Tenant(exports(1, NOW.date(), rows=12), pages={CLOUD_PAGE: "yesterday"})
    Simulator(definition(), tenant, NOW).run()
    assert list(tenant.pages) == [CLOUD_PAGE] and tenant.pages[CLOUD_PAGE].startswith("<!")
    assert "CreateFile" not in tenant.calls


@needs_node
@pytest.mark.parametrize("missing, passes", [("internal", False), ("external", False),
                                             ("external_archive", True), (PACKS, True)])
def test_a_missing_export_stops_the_run_or_is_named(missing, passes):
    files = exports(1, NOW.date(), rows=12)
    files.pop(NAMES.get(missing, missing))
    tenant = Tenant(files, pages={CLOUD_PAGE: "yesterday"})
    if passes:
        Simulator(definition(), tenant, NOW).run()
        assert "WARNING: no " in tenant.messages[-1]
        return
    with pytest.raises(RunFailed, match="Render"):
        Simulator(definition(), tenant, NOW).run()
    assert tenant.pages == {CLOUD_PAGE: "yesterday"}


@needs_node
def test_a_loop_that_ends_early_never_writes_a_page():
    flow = definition(slice_size=5_000)
    read = flow["definition"]["actions"]["Each_export"]["actions"]["Export_found"]["actions"]["Until_read"]
    read["limit"]["count"] = 2
    tenant = Tenant(exports(1, NOW.date(), rows=40), pages={CLOUD_PAGE: "yesterday"})
    with pytest.raises(RunFailed, match="not read to its end"):
        Simulator(flow, tenant, NOW).run()
    assert tenant.pages == {CLOUD_PAGE: "yesterday"}


# ---------------------------------------------------------------- what the factory accepts
def walk(actions):
    for name, action in actions.items():
        yield name, action, actions
        yield from walk(action.get("actions", {}))
        yield from walk(action.get("else", {}).get("actions", {}))


def test_the_definition_has_the_shape_the_factory_accepts():
    flow = definition()
    actions = list(walk(flow["definition"]["actions"]))
    names = [name for name, _, _ in actions]
    assert len(names) == len(set(names))
    connectors = [a["inputs"] for _, a, _ in actions if a["type"] == "OpenApiConnection"]
    for inputs in connectors:
        assert "authentication" not in inputs
        assert inputs["host"]["connectionReferenceName"] == inputs["host"]["apiId"].split("/")[-1]
    assert isinstance(flow["connectionReferences"], list)
    assert ({r["id"] for r in flow["connectionReferences"]} == {i["host"]["apiId"] for i in connectors})
    assert all(set(r) == {"id", "source"} for r in flow["connectionReferences"])
    for name, action, scope in actions:
        assert set(action.get("runAfter", {})) <= set(scope), name
        if action["type"] == "InitializeVariable":
            assert scope is flow["definition"]["actions"], f"{name}: variables start at the top level"
    text = json.dumps(flow)
    assert set(re.findall(r"(?:body|outputs|items)\('([^']+)'\)", text)) <= set(names)
    assert max(len(s) for s in re.findall(r'"@[^"]*"', text)) < 8192
    assert text.isascii()


def test_every_script_call_names_every_parameter():
    """Excel's connector calls a parameter without a visible default required."""
    script = generator.SCRIPT.read_text(encoding="utf-8")
    signature = re.search(r"^function main\((.*?)^\)", script, re.S | re.M).group(1)
    declared = set(re.findall(r"^\s*(\w+):", signature, re.M)) - {"workbook"}
    assert "template" in declared
    calls = [a["inputs"]["parameters"] for _, a, _ in walk(definition()["definition"]["actions"])
             if a["type"] == "OpenApiConnection" and a["inputs"]["host"]["operationId"] == "RunScriptProd"]
    assert len(calls) == 3
    for parameters in calls:
        given = {k.split("/")[1]: v for k, v in parameters.items() if k.startswith("ScriptParameters/")}
        assert set(given) == declared
        assert "" not in given.values()
        assert given["parts"] == []  # the rows travel in `text`


def test_only_the_live_flow_touches_the_live_page():
    test, live = definition(), definition(prepare.LIVE_PAGE)
    assert test["displayName"].endswith("(test)") and not live["displayName"].endswith("(test)")
    assert "/WeekAhead.html" not in json.dumps(test) and "/WeekAhead.html" in json.dumps(live)


def test_the_template_holds_no_address():
    assert "sharepoint.com" not in generator.FLOW.read_text(encoding="utf-8")
    ignored = (generator.REPO_DIR / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert prepare.LOCAL_DIR.relative_to(generator.REPO_DIR).parts[0] == "data" and "/data/" in ignored


# ---------------------------------------------------------------- the questions
def test_a_folder_address_in_every_form():
    expected = {"site": "https://example.sharepoint.com/sites/Team", "dashboard": "/Shared Documents/CPLAN/dashboard"}
    assert prepare.parse_folder_address(ADDRESS) == expected
    assert prepare.parse_folder_address(
        "https://example.sharepoint.com/:f:/r/sites/Team/Shared%20Documents/CPLAN/dashboard?csf=1") == expected
    for wrong in ("", "hello", "https://example.com/sites/Team/Docs/CPLAN/dashboard",
                  "https://example.sharepoint.com/sites/Team/Shared%20Documents/Forms/AllItems.aspx",
                  "https://example.sharepoint.com/:f:/s/Team/Abc123"):
        with pytest.raises(prepare.AnswerError):
            prepare.parse_folder_address(wrong)


def test_the_wrong_code_view_is_refused():
    for raw in ("", "{}", "[1]", RUN_VIEW, code_view("shared_onedriveforbusiness", "ListFolderV2", {"id": ""})):
        with pytest.raises(prepare.AnswerError):
            prepare.parse_input_folder(raw)
    for raw in (LIST_VIEW, code_view("shared_excelonlinebusiness", "RunScriptProd", {"source": "me"}),
                code_view("shared_excelonlinebusiness", "RunScriptProdV2", {
                    "source": "me", "drive": "d", "file": "f", "scriptId": "s"})):
        with pytest.raises(prepare.AnswerError):
            prepare.parse_run_script(raw)


def test_answers_are_asked_once_and_again_after_a_mistake(tmp_path, capsys):
    path = tmp_path / "local" / "settings.json"
    clipboard = iter(["nonsense", ADDRESS, LIST_VIEW, RUN_VIEW])
    asked = []
    settings = prepare.ask_settings(path, ask=asked.append, read=lambda: next(clipboard))
    assert settings == SETTINGS and len(asked) == 4
    assert "keine Ordner-Adresse" in capsys.readouterr().out
    assert prepare.ask_settings(path, ask=asked.append, read=lambda: pytest.fail("asked again")) == SETTINGS


def test_compare_ignores_only_the_minute(tmp_path):
    live, cloud = tmp_path / prepare.LIVE_PAGE, tmp_path / prepare.TEST_PAGE
    assert "fehlt" in prepare.compare(live, cloud)[0]
    live.write_text("<b>Wed 16 Dec 2026, 09:14</b>\nrow 09:00", encoding="utf-8")
    cloud.write_text("<b>Wed 16 Dec 2026, 07:31</b>\nrow 09:00", encoding="utf-8")
    assert prepare.compare(live, cloud) == []
    cloud.write_text("<b>Wed 16 Dec 2026, 07:31</b>\nrow 10:00", encoding="utf-8")
    assert "1 Zeilen verschieden" in prepare.compare(live, cloud)[0]
    cloud.write_text("<b>Thu 17 Dec 2026, 07:31</b>\nrow 09:00", encoding="utf-8")
    assert "Nicht vergleichbar" in prepare.compare(live, cloud)[0]


def _board(*activities, script="run()"):
    data = json.dumps({"activities": {f"a{i}": a for i, a in enumerate(activities)}, "events": {}})
    rows = "\n".join(f"<li>{a['title']} {a['time']}</li>" for a in activities)
    return (f"<b>Thu 17 Dec 2026, 07:31</b>\n{rows}\n"
            f'<div id="board-data" hidden>{data.replace("<", "&lt;")}</div>\n<script>{script}</script>')


def test_compare_says_which_activities_and_fields_differ(tmp_path):
    live, cloud = tmp_path / prepare.LIVE_PAGE, tmp_path / prepare.TEST_PAGE
    one, two, three = ({"tracking_id": f"T{i}", "title": f"Title {i}", "time": "09:00"} for i in (1, 2, 3))

    def said(a, b):
        live.write_text(a, encoding="utf-8")
        cloud.write_text(b, encoding="utf-8")
        return "\n".join(prepare.compare(live, cloud))

    assert said(_board(one, two), _board(one, two)) == ""
    text = said(_board(one, two, three), _board(one, {**two, "time": "10:00"}))
    assert "Aktivitaeten: 3 in WeekAhead.html, 2 in WeekAhead_cloud.html." in text
    assert "Nur in WeekAhead.html: 1\n   T3: Title 3" in text
    assert "Feld 'time' verschieden bei 1, zum Beispiel T2:" in text
    assert "Programmteil der Seite: gleich." in text
    assert "Reihenfolge" in said(_board(one, two), _board(two, one))
    assert said(_board(one).replace("<script>", "\n\n<script>"), _board(one).replace("\n<b", "  \r\n<b")) == ""
    text = said(_board(one), _board(one, script="walk()"))
    assert "nur die Darstellung nicht" in text and "Programmteil der Seite: verschieden.\nErste abweichende Stelle:" in text
    assert text.count("walk()") == 2


def test_compare_prints_when_pages_and_exports_were_written(tmp_path, monkeypatch, capsys):
    (tmp_path / prepare.LIVE_PAGE).write_text(_board({"title": "A", "time": "09:00"}), encoding="utf-8")
    (tmp_path / prepare.TEST_PAGE).write_text(_board({"title": "A", "time": "10:00"}), encoding="utf-8")
    (tmp_path / "x.csv").write_text("a", encoding="utf-8")
    monkeypatch.setattr("pipeline.scripts.synced_folders.resolve_dashboard_dir", lambda _: tmp_path)
    monkeypatch.setattr("pipeline.scripts.process_cplan.find_input_dir", lambda: tmp_path)
    assert prepare.run_compare() == 1
    text = capsys.readouterr().out
    assert "WeekAhead_cloud.html geschrieben:" in text and "Neuester Export:" in text
