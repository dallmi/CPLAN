#!/usr/bin/env python3
"""Write the files that build the agent's data files in the cloud.

    pipeline/cloud/agent-pack.core.ts            written by hand
    pipeline/cloud/agent-pack.office-script.ts   generated: week-ahead.core.ts without its
                                                 `main` + agent-pack.core.ts + tables
    pipeline/cloud/agent-pack.flow.json          generated: the flow, for the flow factory

The sibling of build_cloud_week_ahead.py, whose building blocks it uses. The glossary,
the headers and every list come from the Python modules; the sentences of the summary and
the data-quality file are written out in the script, and
`tests/test_cloud_agent_pack.py` fails when they drift from Python's.

Usage:
    python -m pipeline.scripts.build_cloud_agent_pack           write the files
    python -m pipeline.scripts.build_cloud_agent_pack --check   exit 1 if one is outdated
"""

import json
import re
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

REPO_DIR = Path(__file__).resolve().parents[2]
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from pipeline.report import (agent_pack, calendar_sheet, config as report_config, derive,  # noqa: E402
                             metrics, regions, week_ahead_data)
from pipeline.scripts import build_cloud_week_ahead as week_ahead  # noqa: E402
from pipeline.scripts.build_cloud_week_ahead import (  # noqa: E402
    CLOUD_DIR, EXCEL, ONEDRIVE, SHAREPOINT, after, compose, condition, conn, content, matching, newest,
    set_variable, variable)
from pipeline.scripts.report_calendar import CONFIG  # noqa: E402

CORE = CLOUD_DIR / "agent-pack.core.ts"
SCRIPT = CLOUD_DIR / "agent-pack.office-script.ts"
FLOW = CLOUD_DIR / "agent-pack.flow.json"
FLOW_NAME = "CPLAN - Agent pack"
# Enough of an export to hold its header, with every companion column SharePoint adds.
HEAD = 50_000
VARIANTS = {"none": (), "split": report_config.EXECUTIVES_SPLIT,
            "board": (report_config.EXECUTIVES_BOD,) + report_config.EXECUTIVES_SPLIT}


def pack_config(variant):
    """The pack's config as `resolve_scope` leaves it with or without a member list."""
    config = agent_pack.pack_config(CONFIG)
    if variant == "none":
        return config
    fields = []
    for field in config.breakdown_fields:
        fields.extend(VARIANTS[variant] if field == "executives" else (field,))
    return replace(config, breakdown_fields=tuple(fields))


def glossary(variant):
    scope = SimpleNamespace(membership=None if variant == "none" else object(),
                            frame=SimpleNamespace(columns=list(VARIANTS[variant])),
                            skipped_completeness_fields=[])
    return agent_pack.glossary_text(scope, pack_config(variant))


def tables():
    config = pack_config("none")
    if (config.executives, config.audience_bands, config.include_archived) != ("any", None, True):
        raise SystemExit("agent-pack.core.ts knows no filter on executives, audience or archive")
    return {
        "activityFields": [list(entry) for entry in agent_pack.pack_activity_columns()],
        "packsHeader": list(agent_pack.PACKS_HEADER),
        "packFields": list(agent_pack.PACK_FIELDS),
        "calendarHeader": list(agent_pack.CALENDAR_HEADER),
        "breakdownHeader": list(agent_pack.BREAKDOWN_HEADER),
        "periodsHeader": list(agent_pack.PERIODS_HEADER),
        "rosterHeader": list(agent_pack.ROSTER_HEADER),
        "measures": list(agent_pack.BREAKDOWN_MEASURES),
        "quarterMeasures": list(agent_pack.QUARTER_MEASURES),
        "tautological": {k: list(v) for k, v in agent_pack.TAUTOLOGICAL_MEASURES.items()},
        "periodBlocks": list(agent_pack.PERIOD_BLOCKS),
        "calendarSkipBlocks": list(agent_pack.CALENDAR_SKIP_BLOCKS),
        "partitionFields": sorted(calendar_sheet.PARTITION_BREAKDOWN_FIELDS),
        "splitFields": sorted(calendar_sheet.SPLIT_FIELDS),
        "semicolonFields": sorted(calendar_sheet.PEOPLE_FIELDS | calendar_sheet.PARTITION_BREAKDOWN_FIELDS),
        "breakdownFields": {name: list(pack_config(name).breakdown_fields) for name in VARIANTS},
        "glossary": {name: glossary(name) for name in VARIANTS},
        "describe": {name: [[label, str(value)] for label, value in pack_config(name).describe()]
                     for name in VARIANTS},
        "periodLabel": config.period_label(),
        "regionOrder": list(regions.GROUP_ORDER),
        "largeBands": list(report_config.LARGE_AUDIENCE_BANDS),
        "reportedFields": list(metrics.REPORTED_FIELDS),
        "maxListedWeeks": agent_pack.MAX_LISTED_ACTIVE_WEEKS,
        "rosterBefore": agent_pack.ROSTER_WEEKS_BEFORE,
        "rosterAhead": agent_pack.ROSTER_WEEKS_AHEAD,
        "reportFrom": CONFIG.date_from.isoformat() if CONFIG.date_from else "",
        "reportTo": CONFIG.date_to.isoformat() if CONFIG.date_to else "",
        "excludePriorities": list(CONFIG.exclude_priorities),
        "excludeObjectives": list(CONFIG.exclude_objectives),
        "priorityWords": derive._PRIORITY_WORDS,
        "weekAheadColumns": list(week_ahead_data.COLUMNS),
        "names": {"summary": agent_pack.SUMMARY_NAME, "glossary": agent_pack.GLOSSARY_NAME,
                  "quality": agent_pack.QUALITY_NAME, "calendar": agent_pack.CALENDAR_NAME,
                  "activities": agent_pack.ACTIVITIES_CSV_NAME, "breakdown": agent_pack.BREAKDOWN_NAME,
                  "packs": agent_pack.PACKS_CSV_NAME, "periods": agent_pack.PERIODS_CSV_NAME,
                  "roster": agent_pack.ROSTER_CSV_NAME, "weekAhead": agent_pack.WEEK_AHEAD_CSV_NAME},
    }


def _without(code, name):
    """The core without one top-level function of its own and the comment above it."""
    code, count = re.subn(r"(?:^/\*\*(?:(?!\*/).)*\*/\n)?^function " + name + r"\(.*?^\}\n+", "", code,
                          flags=re.S | re.M)
    if count != 1:
        raise SystemExit(f"{week_ahead.CORE.name}: expected one function {name}")
    return code


def office_script():
    shared = week_ahead.CORE.read_text(encoding="utf-8")
    shared = re.sub(r"\A// VERSION \d+\n", "", shared)
    # The page builder's own assembly is not needed, its week view is (weekOrder).
    for name in ("main", "selfCheck", "renderPage"):
        shared = _without(shared, name)
    own = CORE.read_text(encoding="utf-8")
    marker = "//@@AGENT_TABLES@@"
    if own.count(marker) != 1:
        raise SystemExit(f"{CORE.name}: expected one {marker} line")
    lines = [f"  {json.dumps(key)}: {json.dumps(value)}" for key, value in tables().items()]
    own = own.replace(marker, "// Generated by pipeline/scripts/build_cloud_agent_pack.py from the Python modules.\n"
                              "const AGENT: AgentTables = {\n" + ",\n".join(lines) + "\n};")
    return "// VERSION 1 (agent pack)\n" + week_ahead.assemble(shared + "\n" + own)


# ---------------------------------------------------------------- the flow
UNUSED = {"now": "-", "source": "-", "text": "-", "last": True, "state": "-", "context": "-", "exportedAt": "-"}


def run_script(parameters, run_after):
    return conn(EXCEL, "__RUN_SCRIPT__",
                {f"ScriptParameters/{name}": value for name, value in {**UNUSED, **parameters}.items()}, run_after)


def result(action, name):
    return f"body('{action}')?['result']?['{name}']"


def each_export(loop, matches, found, actions):
    """One loop over the four exports; a missing one is skipped, `start` decides what that means."""
    return {
        "type": "Foreach", "foreach": "@outputs('Exports')",
        "runtimeConfiguration": {"concurrency": {"repetitions": 1}},
        "actions": {
            matches: {"type": "Query", "runAfter": {}, "inputs": {
                "from": "@body('List_exports')?['value']",
                "where": matching(f"items('{loop}')?['prefix']",
                                  f"contains(items('{loop}')?['prefix'], 'archive')")}},
            found: condition({"and": [{"greater": [f"@length(body('{matches}'))", 0]}]}, actions, {},
                             after(matches))}}


def flow():
    left = "sub(length(outputs('Text')), variables('Position'))"
    slices = {
        "Reduce": run_script({
            "mode": "reduce", "now": "@outputs('Now')", "source": "@items('Each_export')?['key']",
            "text": f"@substring(outputs('Text'), variables('Position'), min(__SLICE__, {left}))",
            "last": f"@lessOrEquals({left}, __SLICE__)", "state": "@variables('State')",
            "context": f"@{result('Start', 'context')}",
            "exportedAt": "@string(outputs('File')?['LastModified'])"}, {}),
        "Keep_index": set_variable("AppendToArrayVariable", "Index", f"@{result('Reduce', 'index')}",
                                   after("Reduce")),
        "Keep_week": set_variable("AppendToArrayVariable", "Week", f"@{result('Reduce', 'week')}",
                                  after("Keep_index")),
        "Keep_lines": set_variable("AppendToArrayVariable", "Lines", f"@{result('Reduce', 'lines')}",
                                   after("Keep_week")),
        "Keep_state": set_variable("SetVariable", "State", f"@{result('Reduce', 'state')}", after("Keep_lines")),
        "Move_on": set_variable("IncrementVariable", "Position", f"@int({result('Reduce', 'consumed')})",
                                after("Keep_state")),
    }
    read_export = {
        "File": compose(f"@{newest('Matches')}"),
        "Get_export": conn(ONEDRIVE, "GetFileContent",
                           {"id": "@outputs('File')?['Id']", "inferContentType": False}, after("File")),
        "Text": compose(f"@{content('Get_export')}", after("Get_export")),
        "Start_at_0": set_variable("SetVariable", "Position", 0, after("Text")),
        # An expression, not "": the designer refuses to save a Set variable with an empty value.
        "Clear_state": set_variable("SetVariable", "State", "@string('')", after("Start_at_0")),
        "Until_read": {"type": "Until", "runAfter": after("Clear_state"), "actions": slices,
                       "expression": "@greaterOrEquals(variables('Position'), length(outputs('Text')))",
                       "limit": {"count": 200, "timeout": "PT1H"}},
    }
    read_head = {
        "Get_head": conn(ONEDRIVE, "GetFileContent",
                         {"id": f"@{newest('Head_matches')}?['Id']", "inferContentType": False}),
        "Head_text": compose(f"@{content('Get_head')}", after("Get_head")),
        "Keep_head": set_variable("AppendToArrayVariable", "Heads", {
            "source": "@items('Each_head')?['key']",
            "head": f"@substring(outputs('Head_text'), 0, min({HEAD}, length(outputs('Head_text'))))"},
            after("Head_text")),
    }
    given = "@concat('{\"context\":', " + result("Start", "context") + ", ',\"packs\":', " \
            + result("Start", "packs") + ", '}')"
    joined = "@concat('[', join(variables('{}'), ','), ']')"
    names = tables()["names"]
    actions = {
        "Now": compose("@utcNow()"),
        "Exports": compose(week_ahead.export_prefixes(), after("Now")),
    }
    previous = "Exports"
    for name, kind, value in (("Heads", "array", []), ("Index", "array", []), ("Week", "array", []),
                              ("Lines", "array", []), ("Position", "integer", 0), ("State", "string", ""),
                              ("Activities", "string", "")):
        actions[name] = variable(name, kind, value, after(previous))
        previous = name
    actions.update({
        "List_exports": conn(ONEDRIVE, "ListFolderV2", {"id": "__INPUT_FOLDER_ID__"}, after(previous)),
        "Each_head": {**each_export("Each_head", "Head_matches", "Head_found", read_head),
                      "runAfter": after("List_exports")},
        "Pack_files": {"type": "Query", "runAfter": after("Each_head"), "inputs": {
            "from": "@body('List_exports')?['value']",
            "where": matching("'communicationpacks'", "true")}},
        # Without a pack list this fails, and nothing is written: the agent keeps yesterday's whole set.
        "Get_packs": conn(ONEDRIVE, "GetFileContent",
                          {"id": f"@{newest('Pack_files')}?['Id']", "inferContentType": False}, after("Pack_files")),
        "Start": run_script({"mode": "start", "text": "@string(variables('Heads'))",
                             "context": f"@{content('Get_packs')}"}, after("Get_packs")),
        "Each_export": {**each_export("Each_export", "Matches", "Export_found", read_export),
                        "runAfter": after("Start")},
        "Figures": run_script({"mode": "figures", "now": "@outputs('Now')", "text": joined.format("Index"),
                               "context": given}, after("Each_export")),
        "Week_ahead": run_script({"mode": "week", "now": "@outputs('Now')", "text": joined.format("Week"),
                                  "context": f"@{result('Start', 'details')}"}, after("Figures")),
        "Drop": compose(f"@json({result('Figures', 'drop')})", after("Week_ahead")),
        # 05 is put together here: the finished lines of every slice without the older copies.
        "Each_part": {
            "type": "Foreach", "foreach": "@variables('Lines')", "runAfter": after("Drop"),
            "runtimeConfiguration": {"concurrency": {"repetitions": 1}},
            "actions": {
                "Part": compose("@json(items('Each_part'))"),
                "Older": compose("@outputs('Drop')?[outputs('Part')?['part']]", after("Part")),
                "Newest_lines": {"type": "Query", "runAfter": after("Older"), "inputs": {
                    "from": "@outputs('Part')?['rows']",
                    "where": "@not(contains(outputs('Older'), item()?['k']))"}},
                "Line_texts": {"type": "Select", "runAfter": after("Newest_lines"), "inputs": {
                    "from": "@body('Newest_lines')", "select": "@item()?['t']"}},
                "Add_lines": set_variable("AppendToStringVariable", "Activities",
                                          "@join(body('Line_texts'), '')", after("Line_texts")),
            }},
        "Activities_file": compose({"name": names["activities"],
                                    "body": f"@concat({result('Figures', 'head')}, variables('Activities'))"},
                                   after("Each_part")),
        # Everything exists before the first file is written; the summary is the last one.
        "Files": compose(f"@union(createArray(outputs('Activities_file')), json({result('Week_ahead', 'files')}), "
                         f"json({result('Figures', 'files')}))", after("Activities_file")),
        "Each_file": {
            "type": "Foreach", "foreach": "@outputs('Files')", "runAfter": after("Files"),
            "runtimeConfiguration": {"concurrency": {"repetitions": 1}},
            "actions": {
                "Find_file": conn(SHAREPOINT, "GetFileMetadataByPath", {
                    "dataset": "__SITE_URL__",
                    "path": "@concat('__AGENT_FOLDER__/', items('Each_file')?['name'])"}),
                "File_exists": condition(
                    {"and": [{"equals": ["@outputs('Find_file')?['statusCode']", 200]}]},
                    {"Update_file": conn(SHAREPOINT, "UpdateFile", {
                        "dataset": "__SITE_URL__", "id": "@body('Find_file')?['Id']",
                        "body": "@items('Each_file')?['body']"})},
                    {"Create_file": conn(SHAREPOINT, "CreateFile", {
                        "dataset": "__SITE_URL__", "folderPath": "__AGENT_FOLDER__",
                        "name": "@items('Each_file')?['name']", "body": "@items('Each_file')?['body']"})},
                    after("Find_file", "Succeeded", "Failed"))}},
    })
    definition = week_ahead.flow()
    definition["displayName"] = FLOW_NAME
    inner = definition["definition"]
    inner["actions"] = actions
    # After the Week Ahead flow, which reads the same folder at 6:30.
    inner["triggers"]["Every_morning"]["recurrence"]["schedule"] = {"hours": ["7"], "minutes": [0]}
    return definition


def outputs():
    return {SCRIPT: office_script(), FLOW: json.dumps(flow(), indent=2) + "\n"}


def main(argv=None):
    return week_ahead.write_outputs(outputs(), argv)


if __name__ == "__main__":
    raise SystemExit(main())
