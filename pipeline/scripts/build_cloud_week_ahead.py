#!/usr/bin/env python3
"""Write the files that build the Week Ahead page in the cloud.

    pipeline/cloud/week-ahead.core.ts            written by hand
    pipeline/cloud/week-ahead.office-script.ts   generated: core + tables; paste into Excel
    pipeline/cloud/week-ahead.page.html          generated: the page template with its scripts inlined
    pipeline/cloud/week-ahead.flow.json          generated: the flow, for the flow factory

The tables (column names, regions, bands, limits) are read from the Python modules,
so a new region or a renamed column reaches the cloud version by running this again.
`tests/test_cloud_week_ahead.py` fails while a generated file is out of date.

Rules for a definition the factory accepts (learned in the real environment on
2026-12-09): connector actions are OpenApiConnection with host.connectionReferenceName
and no "authentication"; connectionReferences is a list of {id, source}.

Usage:
    python -m pipeline.scripts.build_cloud_week_ahead           write the files
    python -m pipeline.scripts.build_cloud_week_ahead --check   exit 1 if one is outdated
"""

import html
import json
import re
import sys
from html.entities import html5, name2codepoint
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[2]
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from pipeline.report import (coming_up, coming_up_render, config, data, derive,  # noqa: E402
                             regions, week_frame)
from pipeline.scripts import process_cplan  # noqa: E402

CLOUD_DIR = REPO_DIR / "pipeline" / "cloud"
CORE = CLOUD_DIR / "week-ahead.core.ts"
SCRIPT = CLOUD_DIR / "week-ahead.office-script.ts"
PAGE = CLOUD_DIR / "week-ahead.page.html"
FLOW = CLOUD_DIR / "week-ahead.flow.json"

# What pandas reads as an empty cell. Written out because the set belongs to the
# exports' meaning, not to a pandas version; a test compares it with pandas' own.
NA_VALUES = ("", "#N/A", "#N/A N/A", "#NA", "-1.#IND", "-1.#QNAN", "-NaN", "-nan", "1.#IND",
             "1.#QNAN", "<NA>", "N/A", "NA", "NULL", "NaN", "None", "n/a", "nan", "null")


def _labels(columns):
    return [[label, columns[label]] for label in sorted(columns, key=len, reverse=True)]


def _entities():
    """The HTML 4 names plus those a browser accepts without a semicolon."""
    names = {f"{name};" for name in name2codepoint} | {"apos;"}
    names |= {name for name in html5 if not name.endswith(";")}
    return {name: html5[name] for name in sorted(names)}


def tables():
    return {
        "activityColumns": _labels(process_cplan.COLUMN_MAP),
        "packColumns": _labels(process_cplan.PACKS_COLUMN_MAP),
        "lookupColumns": sorted(process_cplan.SP_LOOKUP_COLUMNS),
        "packLookupColumns": sorted(process_cplan.PACKS_LOOKUP_COLUMNS),
        "htmlColumns": ["activity_description", "bod_geb", "other_executives"],
        "naValues": list(NA_VALUES),
        "notHidden": sorted(process_cplan._NOT_HIDDEN),
        "completenessCommon": list(data.COMPLETENESS_FIELDS_COMMON),
        "completenessInternal": list(data.COMPLETENESS_FIELDS_INTERNAL),
        "bands": list(config.AUDIENCE_BANDS),
        "bandUnknown": config.BAND_UNKNOWN,
        "bandBounds": [{"upper": upper, "band": band} for upper, band in derive._BAND_BOUNDS],
        "bandOver": config.BAND_OVER_100K,
        "bandLookup": derive._BAND_LOOKUP,
        "globalValues": sorted(regions.GLOBAL_VALUES),
        "regionPrefixes": regions.REGION_PREFIXES,
        "countryGroup": regions.COUNTRY_GROUP,
        "countryByKey": regions._COUNTRY_BY_KEY,
        "countryAliases": regions.COUNTRY_ALIASES,
        "cityCountry": regions.CITY_COUNTRY,
        "groupGlobal": regions.GROUP_GLOBAL,
        "groupUnmapped": regions.GROUP_UNMAPPED,
        "fieldLabels": coming_up_render.FIELD_LABELS,
        "levelNames": coming_up_render.LEVEL_NAMES,
        "levelOrder": list(coming_up.LEVEL_ORDER),
        "maxEventActivities": coming_up.MAX_EVENT_ACTIVITIES,
        "seriesAfterDays": coming_up.SERIES_AFTER_DAYS,
        "shortNoticeDays": config.SHORT_NOTICE_DAYS,
        "staleExportDays": week_frame.STALE_EXPORT_DAYS,
        "weeks": week_frame.WEEKS,
        "firstNextWeekWeekday": week_frame.FIRST_NEXT_WEEK_WEEKDAY,
        "stripMaxPx": coming_up_render.STRIP_MAX_PX,
        "stripMinPx": coming_up_render.STRIP_MIN_PX,
        "topItems": coming_up_render.TOP_ITEMS,
        "rowNames": re.findall(r"^\[(\w+)\]$", coming_up_render.TEMPLATE_PATH.read_text(
            encoding="utf-8").split("<!--ROWS\n")[1], re.M),
        "timeZones": process_cplan._TIME_ZONE_BY_KEY,
        "zonePlaces": coming_up.ZONE_PLACES,
        "entities": _entities(),
        "invalidCharrefs": {str(code): text for code, text in html._invalid_charrefs.items()},
    }


def _ascii(text):
    """Non-ASCII characters as \\uXXXX: the script travels through a clipboard."""
    return re.sub(r"[^\x00-\x7f]", lambda m: "".join(
        f"\\u{unit:04x}" for unit in memoryview(m.group().encode("utf-16-le")).cast("H")), text)


def office_script():
    return assemble(CORE.read_text(encoding="utf-8"))


def assemble(core):
    """The hand-written code with the tables and the list of its own functions put in."""
    marker = "//@@TABLES@@"
    if core.count(marker) != 1:
        raise SystemExit(f"{CORE.name}: expected one {marker} line")
    lines = [f"  {json.dumps(key)}: {json.dumps(value)}" for key, value in tables().items()]
    block = ("// Generated by pipeline/scripts/build_cloud_week_ahead.py from the Python modules.\n"
             "const TABLES: Tables = {\n" + ",\n".join(lines) + "\n};")
    names = re.findall(r"^function (\w+)\(", core, re.M)
    sources = ("// Generated: the code of every function that does not touch the workbook, as Excel runs it.\n"
               "function functionSources(): string[][] {\n  return [\n"
               + ",\n".join(f'    ["{name}", String({name})]' for name in names
                             if name not in ("main", "readMembers", "converted"))
               + "\n  ];\n}")
    listing = "//@@FUNCTIONS@@"
    if core.count(listing) != 1:
        raise SystemExit(f"{CORE.name}: expected one {listing} line")
    return _ascii(core.replace(marker, block).replace(listing, sources))


def page_template():
    text = coming_up_render.TEMPLATE_PATH.read_text(encoding="utf-8")
    for name, code in (("xlsx_js", coming_up_render.xlsx_writer()),
                       ("pdf_js", coming_up_render.pdf_writer())):
        slot = "{{ " + name + " }}"
        if text.count(slot) != 1:
            raise SystemExit(f"the page template has no single {slot}")
        if re.search(r"\{\{\s*\w+\s*\}\}", code) or "<!--ROWS" in code:
            raise SystemExit(f"{name} contains something the template engine would replace")
        text = text.replace(slot, code)
    return text


# ---------------------------------------------------------------- the flow
API = "/providers/Microsoft.PowerApps/apis/"
SCHEMA = ("https://schema.management.azure.com/providers/Microsoft.Logic/schemas/"
          "2016-06-01/workflowdefinition.json#")
ONEDRIVE, SHAREPOINT, EXCEL = "shared_onedriveforbusiness", "shared_sharepointonline", "shared_excelonlinebusiness"
FLOW_NAME = "CPLAN - Week Ahead page"
# The order process_cplan.INPUT_FILES reads them in.
EXPORTS = ("internal", "external", "internal_archive", "external_archive")


def conn(api, operation, parameters, run_after=None):
    return {"type": "OpenApiConnection", "runAfter": run_after or {},
            "inputs": {"host": {"connectionReferenceName": api, "connectionName": api,
                                "operationId": operation, "apiId": API + api},
                       "parameters": parameters}}


# The Excel connector requires every parameter of the script that shows no default, and
# an empty text counts as none. A mode never reads the parameters it is not given here.
UNUSED = {"now": "-", "source": "-", "text": "-", "last": True, "state": "-", "parts": [],
          "exportedAt": "-", "packs": "-", "template": "-"}


def run_script(parameters, run_after):
    """prepare_cloud_flow.py adds where the workbook and the script are."""
    return conn(EXCEL, "__RUN_SCRIPT__",
                {f"ScriptParameters/{name}": value for name, value in {**UNUSED, **parameters}.items()},
                run_after)


def after(name, *states):
    return {name: list(states) or ["Succeeded"]}


def compose(inputs, run_after=None):
    return {"type": "Compose", "inputs": inputs, "runAfter": run_after or {}}


def variable(name, kind, value, run_after):
    return {"type": "InitializeVariable", "runAfter": run_after,
            "inputs": {"variables": [{"name": name, "type": kind, "value": value}]}}


def set_variable(kind, name, value, run_after):
    return {"type": kind, "inputs": {"name": name, "value": value}, "runAfter": run_after}


def condition(expression, yes, no, run_after):
    return {"type": "If", "expression": expression, "actions": yes,
            "else": {"actions": no}, "runAfter": run_after}


def matching(prefix, archive):
    """Files of one export by name, as find_input_files picks them."""
    name = "toLower(item()?['Name'])"
    return (f"@and(not(equals(item()?['IsFolder'], true)), startsWith({name}, {prefix}), "
            f"endsWith({name}, '.csv'), or({archive}, not(contains({name}, 'archive'))))")


def newest(action):
    return f"last(sort(body('{action}'), 'LastModified'))"


def content(action):
    return f"base64ToString(body('{action}')?['$content'])"


def export_prefixes():
    return [{"key": key, "prefix": process_cplan.INPUT_FILES[key].split("*")[0].lower()} for key in EXPORTS]


def flow():
    left = "sub(length(outputs('Text')), variables('Position'))"
    slices = {
        "Reduce": run_script({
            "mode": "reduce", "now": "@outputs('Now')", "source": "@items('Each_export')?['key']",
            "text": f"@substring(outputs('Text'), variables('Position'), min(__SLICE__, {left}))",
            "last": f"@lessOrEquals({left}, __SLICE__)",
            "state": "@variables('State')",
            "exportedAt": "@string(outputs('File')?['LastModified'])"}, {}),
        "Keep_rows": set_variable("AppendToArrayVariable", "Parts",
                                  "@body('Reduce')?['result']?['rows']", after("Reduce")),
        "Keep_state": set_variable("SetVariable", "State",
                                   "@body('Reduce')?['result']?['state']", after("Keep_rows")),
        "Move_on": set_variable("IncrementVariable", "Position",
                                "@int(body('Reduce')?['result']?['consumed'])", after("Keep_state")),
    }
    read_export = {
        "File": compose(f"@{newest('Matches')}"),
        "Get_export": conn(ONEDRIVE, "GetFileContent",
                           {"id": "@outputs('File')?['Id']", "inferContentType": False}, after("File")),
        "Text": compose(f"@{content('Get_export')}", after("Get_export")),
        "Start_at_0": set_variable("SetVariable", "Position", 0, after("Text")),
        # An expression, not "": the designer refuses to save a Set variable with an empty value.
        "Clear_state": set_variable("SetVariable", "State", "@string('')", after("Start_at_0")),
        # Reaching the limit does not fail the loop; `render` refuses an export
        # whose last slice never arrived.
        "Until_read": {"type": "Until", "runAfter": after("Clear_state"), "actions": slices,
                       "expression": "@greaterOrEquals(variables('Position'), length(outputs('Text')))",
                       "limit": {"count": 200, "timeout": "PT1H"}},
    }
    actions = {
        "Now": compose("@utcNow()"),
        "Exports": compose(export_prefixes(), after("Now")),
        "Parts": variable("Parts", "array", [], after("Exports")),
        "Position": variable("Position", "integer", 0, after("Parts")),
        "State": variable("State", "string", "", after("Position")),
        "Packs": variable("Packs", "string", "", after("State")),
        "List_exports": conn(ONEDRIVE, "ListFolderV2", {"id": "__INPUT_FOLDER_ID__"}, after("Packs")),
        "Each_export": {
            "type": "Foreach", "foreach": "@outputs('Exports')", "runAfter": after("List_exports"),
            "runtimeConfiguration": {"concurrency": {"repetitions": 1}},
            "actions": {
                "Matches": {"type": "Query", "runAfter": {}, "inputs": {
                    "from": "@body('List_exports')?['value']",
                    "where": matching("items('Each_export')?['prefix']",
                                      "contains(items('Each_export')?['prefix'], 'archive')")}},
                "Export_found": condition({"and": [{"greater": ["@length(body('Matches'))", 0]}]},
                                          read_export, {}, after("Matches")),
            }},
        "Pack_files": {"type": "Query", "runAfter": after("Each_export"), "inputs": {
            "from": "@body('List_exports')?['value']",
            "where": matching("'communicationpacks'", "true")}},
        "Packs_found": condition(
            {"and": [{"greater": ["@length(body('Pack_files'))", 0]}]},
            {"Get_packs": conn(ONEDRIVE, "GetFileContent",
                               {"id": f"@{newest('Pack_files')}?['Id']", "inferContentType": False}),
             "Read_packs": run_script({"mode": "packs", "text": f"@{content('Get_packs')}"},
                                      after("Get_packs")),
             "Keep_packs": set_variable("SetVariable", "Packs", "@body('Read_packs')?['result']?['rows']",
                                        after("Read_packs"))},
            {}, after("Pack_files")),
        "Get_template": conn(SHAREPOINT, "GetFileContentByPath", {
            "dataset": "__SITE_URL__", "path": "__CLOUD_FOLDER__/" + PAGE.name,
            "inferContentType": False}, after("Packs_found")),
        "Render": run_script({
            "mode": "render", "now": "@outputs('Now')", "text": "@concat('[', join(variables('Parts'), ','), ']')",
            "packs": "@variables('Packs')", "template": f"@{content('Get_template')}"},
            after("Get_template")),
        "Find_page": conn(SHAREPOINT, "GetFileMetadataByPath", {
            "dataset": "__SITE_URL__", "path": "__DASHBOARD_FOLDER__/__OUTPUT_NAME__"}, after("Render")),
        "Page_exists": condition(
            {"and": [{"equals": ["@outputs('Find_page')?['statusCode']", 200]}]},
            {"Update_page": conn(SHAREPOINT, "UpdateFile", {
                "dataset": "__SITE_URL__", "id": "@body('Find_page')?['Id']",
                "body": "@body('Render')?['result']?['html']"})},
            {"Create_page": conn(SHAREPOINT, "CreateFile", {
                "dataset": "__SITE_URL__", "folderPath": "__DASHBOARD_FOLDER__", "name": "__OUTPUT_NAME__",
                "body": "@body('Render')?['result']?['html']"})},
            after("Find_page", "Succeeded", "Failed")),
    }
    trigger = {"Every_morning": {"type": "Recurrence", "recurrence": {
        "frequency": "Day", "interval": 1, "timeZone": "W. Europe Standard Time",
        "schedule": {"hours": ["6"], "minutes": [30]}}}}
    return {
        "displayName": FLOW_NAME,
        "connectionReferences": [{"id": API + api, "source": "Embedded"}
                                 for api in (ONEDRIVE, SHAREPOINT, EXCEL)],
        "definition": {
            "$schema": SCHEMA, "contentVersion": "1.0.0.0",
            "parameters": {"$connections": {"defaultValue": {}, "type": "Object"},
                           "$authentication": {"defaultValue": {}, "type": "SecureObject"}},
            "triggers": trigger, "actions": actions}}


def outputs():
    return {SCRIPT: office_script(), PAGE: page_template(),
            FLOW: json.dumps(flow(), indent=2) + "\n"}


def main(argv=None):
    return write_outputs(outputs(), argv)


def write_outputs(files, argv=None):
    check = "--check" in (sys.argv[1:] if argv is None else argv)
    stale = []
    for path, text in files.items():
        if path.is_file() and path.read_bytes() == text.encode("utf-8"):
            continue
        stale.append(path.name)
        if not check:
            path.write_bytes(text.encode("utf-8"))
    print(("Outdated: " if check else "Wrote: ") + (", ".join(stale) or "nothing, all current"))
    return 1 if check and stale else 0


if __name__ == "__main__":
    raise SystemExit(main())
