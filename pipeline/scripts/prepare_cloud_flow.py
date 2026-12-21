#!/usr/bin/env python3
"""Fill the Week Ahead flow definition and put it on the clipboard for the flow factory.

`pipeline/cloud/week-ahead.flow.json` holds placeholders where the tenant's addresses
belong, so none of them ever reaches the repository. This script asks for them once:

  1. the address of the dashboard folder in SharePoint, from the address bar;
  2. the code view of the action that lists the OneDrive Input folder;
  3. the code view of the action that runs the Office Script.

2 and 3 come from a small probe flow built by hand (pipeline/cloud/README.md). Reading
them there is the reliable way: the ids of a folder, a workbook and a script are
Power Automate's own, and the probe's green run proves that the three may be used.

The answers stay in `data/cloud-flow/`, which git ignores.
Python standard library only.

Usage:
    python pipeline/scripts/prepare_cloud_flow.py            writes WeekAhead_cloud.html, beside the live page
    python pipeline/scripts/prepare_cloud_flow.py --live     writes WeekAhead.html, the live page
    python pipeline/scripts/prepare_cloud_flow.py --ask      ask again instead of using the saved answers
    python pipeline/scripts/prepare_cloud_flow.py --compare  is the cloud page the same as the live one?
"""

import argparse
import html
import json
import os
import re
import subprocess
import sys
import urllib.parse
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[2]
TEMPLATE = REPO_DIR / "pipeline" / "cloud" / "week-ahead.flow.json"
LOCAL_DIR = REPO_DIR / "data" / "cloud-flow"
TEST_PAGE, LIVE_PAGE = "WeekAhead_cloud.html", "WeekAhead.html"
CLOUD_FOLDER = "cloud"
# Characters of an export per script call. The Excel connector takes 5 MB per request;
# a quote takes 2 bytes there, so a slice stays below 4 MB. Each call costs about 12 s,
# most of it for starting Excel, so fewer and larger slices are faster.
SLICE = 2_000_000
RUN_SCRIPT = "__RUN_SCRIPT__"
PARAMETER = "ScriptParameters/"


class AnswerError(ValueError):
    """What was pasted is not what was asked for; the message says what to do."""


def parse_folder_address(raw):
    """Site and site-relative folder from the address of a SharePoint folder."""
    parts = urllib.parse.urlsplit(raw.strip().strip('"'))
    path = urllib.parse.unquote(parts.path)
    query = urllib.parse.parse_qs(parts.query)
    if "id" in query:
        path = query["id"][0]
    link = re.match(r"^/:[a-z]:/r(/.*)$", path, re.I)
    path = link.group(1) if link else path
    segments = [segment for segment in path.split("/") if segment]
    if (parts.scheme != "https" or not (parts.hostname or "").lower().endswith(".sharepoint.com")
            or len(segments) < 4 or segments[0].lower() not in ("sites", "teams")
            or any(s.lower() == "forms" or s.lower().endswith(".aspx") for s in segments[2:])):
        raise AnswerError("Das ist keine Ordner-Adresse. Den Ordner 'dashboard' in SharePoint oeffnen "
                          "und die Adresse aus der Adresszeile kopieren.")
    return {"site": f"https://{parts.hostname}/{segments[0]}/{segments[1]}",
            "dashboard": "/" + "/".join(segments[2:])}


def parse_action(raw, connector, operations):
    """Operation and parameters from an action's code view."""
    try:
        action = json.loads(raw.strip().lstrip("﻿"))
        host, parameters = action["inputs"]["host"], action["inputs"]["parameters"]
        operation, api = host["operationId"], host["apiId"]
    except (ValueError, KeyError, TypeError):
        raise AnswerError("Das ist nicht die Codeansicht einer Aktion. Aktion anklicken, Reiter "
                          "'Codeansicht', alles kopieren.") from None
    if api.rsplit("/", 1)[-1] != connector or operation not in operations:
        raise AnswerError(f"Das ist die falsche Aktion ({operation}). Erwartet: {' oder '.join(operations)}.")
    return operation, parameters


def parse_input_folder(raw):
    _, parameters = parse_action(raw, "shared_onedriveforbusiness", ("ListFolderV2", "ListFolder"))
    if not parameters.get("id"):
        raise AnswerError("In der Aktion ist noch kein Ordner ausgewaehlt.")
    return {"input_folder": parameters["id"]}


def parse_run_script(raw):
    operation, parameters = parse_action(raw, "shared_excelonlinebusiness",
                                         ("RunScriptProd", "RunScriptProdV2"))
    fixed = {k: v for k, v in parameters.items() if not k.lower().startswith("scriptparameters")}
    needed = {"source", "drive", "file", "scriptId"}
    if operation == "RunScriptProdV2":
        needed |= {"scriptSource", "scriptDrive"}
    missing = sorted(name for name in needed if not fixed.get(name))
    if missing:
        raise AnswerError("In der Aktion fehlt noch eine Auswahl: " + ", ".join(missing) + ".")
    return {"run_script": {"operation": operation, "parameters": fixed}}


QUESTIONS = (
    (parse_folder_address, "site",
     "SharePoint: den Ordner CPLAN > dashboard oeffnen und die Adresse aus der Adresszeile kopieren."),
    (parse_input_folder, "input_folder",
     "Probe-Flow: Aktion 'Dateien im Ordner auflisten' anklicken, Reiter 'Codeansicht', alles kopieren."),
    (parse_run_script, "run_script",
     "Probe-Flow: Aktion 'Skript ausfuehren' anklicken, Reiter 'Codeansicht', alles kopieren."),
)


def fill(template, settings, output_name, slice_size=SLICE):
    """The finished definition; refuses to leave a placeholder behind."""
    values = {
        "__SITE_URL__": settings["site"],
        "__DASHBOARD_FOLDER__": settings["dashboard"],
        "__CLOUD_FOLDER__": settings["dashboard"].rsplit("/", 1)[0] + "/" + CLOUD_FOLDER,
        "__INPUT_FOLDER_ID__": settings["input_folder"],
        "__OUTPUT_NAME__": output_name,
        "__SLICE__": str(slice_size),
    }
    run = settings["run_script"]

    def walk(node):
        if isinstance(node, str):
            for name, value in values.items():
                node = node.replace(name, value)
            return node
        if isinstance(node, list):
            return [walk(item) for item in node]
        if not isinstance(node, dict):
            return node
        node = {key: walk(value) for key, value in node.items()}
        if node.get("host", {}).get("operationId") == RUN_SCRIPT:
            node["host"]["operationId"] = run["operation"]
            node["parameters"] = {**run["parameters"], **node["parameters"]}
        return node

    definition = walk(json.loads(template))
    left = sorted(set(re.findall(r"__[A-Z_]+__", json.dumps(definition))))
    if left:
        raise ValueError("placeholders not filled: " + ", ".join(left))
    if output_name != LIVE_PAGE:
        definition["displayName"] += " (test)"
    return definition


# ---------------------------------------------------------------- clipboard and questions
def clipboard_get():
    command = (["powershell", "-NoProfile", "-Command",
                "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw"]
               if os.name == "nt" else ["pbpaste"])
    return subprocess.run(command, capture_output=True, check=True).stdout.decode("utf-8", "replace")


def clipboard_set(text):
    command, encoding = (["clip"], "utf-16-le") if os.name == "nt" else (["pbcopy"], "utf-8")
    subprocess.run(command, input=text.encode(encoding), check=True)


def load_settings(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def ask_settings(path, again=False, ask=input, read=clipboard_get):
    settings = {} if again else load_settings(path)
    for number, (parse, key, text) in enumerate(QUESTIONS, 1):
        if key in settings:
            continue
        print(f"\n{number} von {len(QUESTIONS)}: {text}")
        while True:
            ask("   Kopiert? Dann hier Enter druecken. ")
            try:
                settings.update(parse(read()))
                break
            except AnswerError as error:
                print(f"   {error}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(settings, indent=2), encoding="utf-8")
        print("   Gespeichert (nur auf diesem Rechner).")
    return settings


# ---------------------------------------------------------------- comparing the two pages
_WRITTEN_AT = re.compile(r"\b((?:Mon|Tue|Wed|Thu|Fri|Sat|Sun) \d{1,2} [A-Z][a-z]{2} \d{4}), \d{2}:\d{2}\b")


def compare(live, cloud):
    """What differs between two pages, apart from the minute each was written."""
    pages = []
    for path in (live, cloud):
        if not path.is_file():
            return [f"{path.name} fehlt in {path.parent}"]
        text = path.read_text(encoding="utf-8")
        days = _WRITTEN_AT.findall(text)
        # Blank lines and line ends do not count: a copy saved through a browser gains
        # or loses them around the inlined scripts, and they change nothing on the page.
        lines = [line.rstrip() for line in _WRITTEN_AT.sub(r"\1", text).splitlines()]
        pages.append((days[0] if days else "", [line for line in lines if line]))
    if pages[0][0] != pages[1][0]:
        return [f"Nicht vergleichbar: {live.name} ist vom {pages[0][0]}, {cloud.name} vom {pages[1][0]}. "
                "Beide am selben Tag erzeugen."]
    differ = [i for i, (a, b) in enumerate(zip(pages[0][1], pages[1][1]), 1) if a != b]
    if len(pages[0][1]) != len(pages[1][1]):
        differ.append(min(len(pages[0][1]), len(pages[1][1])) + 1)
    if not differ:
        return []
    return [f"{len(differ)} Zeilen verschieden, die erste ist Zeile {differ[0]}.",
            *explain("\n".join(pages[0][1]), "\n".join(pages[1][1]))]


_BOARD = re.compile(r'<div id="board-data" hidden>(.*?)</div>', re.S)
EXAMPLES = 3


def _short(value, start=0, width=70):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    part = text[start:start + width]
    return ("..." if start else "") + part + ("..." if len(text) > start + width else "")


def _activities(page):
    """The activities a page carries in its data block, in their order on the page."""
    block = _BOARD.search(page)
    if not block:
        return None
    return list(json.loads(html.unescape(block.group(1)))["activities"].values())


def _by_id(activities):
    """Activities by tracking id; one that has none, or shares it, stays apart."""
    found, seen = {}, Counter()
    for activity in activities:
        name = activity.get("tracking_id") or f"{activity.get('day')} {activity.get('title')}"
        found[name, seen[name]] = activity
        seen[name] += 1
    return found


def explain(live, cloud):
    """In words: which activities and which of their fields differ."""
    ours, theirs = _activities(live), _activities(cloud)
    if ours is None or theirs is None:
        return _first_difference(live, cloud)
    a, b = _by_id(ours), _by_id(theirs)
    lines = [f"Aktivitaeten: {len(a)} in {LIVE_PAGE}, {len(b)} in {TEST_PAGE}."]
    for name, mine, other in ((LIVE_PAGE, a, b), (TEST_PAGE, b, a)):
        only = [key for key in mine if key not in other]
        if only:
            lines.append(f"Nur in {name}: {len(only)}")
            lines += [f"   {key[0]}: {_short(mine[key].get('title') or '')}" for key in only[:EXAMPLES]]
    both = [key for key in a if key in b]
    fields = defaultdict(list)
    for key in both:
        for field in sorted(set(a[key]) | set(b[key])):
            if a[key].get(field) != b[key].get(field):
                fields[field].append(key)
    for field, keys in sorted(fields.items(), key=lambda entry: -len(entry[1])):
        one, two = a[keys[0]].get(field), b[keys[0]].get(field)
        at = 0
        if isinstance(one, str) and isinstance(two, str):
            at = max(0, next((i for i, (x, y) in enumerate(zip(one, two)) if x != y),
                             min(len(one), len(two))) - 20)
        lines += [f"Feld '{field}' verschieden bei {len(keys)}, zum Beispiel {keys[0][0]}:",
                  f"   {LIVE_PAGE}: {_short(one, at)}", f"   {TEST_PAGE}: {_short(two, at)}"]
    if both != [key for key in b if key in a]:
        lines.append("Die Reihenfolge der gemeinsamen Aktivitaeten ist verschieden.")
    elif len(both) == len(a) == len(b) and not fields:
        lines.append("Die Aktivitaeten selbst sind gleich, nur die Darstellung nicht.")
    code = [page[_BOARD.search(page).end():] for page in (live, cloud)]
    lines.append(f"Programmteil der Seite: {'gleich' if code[0] == code[1] else 'verschieden'}.")
    if code[0] != code[1]:
        lines += _first_difference(*code)
    return lines + _first_difference(live, cloud)


def _first_difference(live, cloud):
    """The text around the first character that differs."""
    at = next((i for i, (a, b) in enumerate(zip(live, cloud)) if a != b), min(len(live), len(cloud)))
    return ["Erste abweichende Stelle:"] + [
        f"   {name}: {page[max(0, at - 60):at + 60]!r}" for name, page in ((LIVE_PAGE, live), (TEST_PAGE, cloud))]


def _times(folder):
    """When each page and the newest export were written; a newer export explains a difference."""
    from pipeline.scripts.process_cplan import find_input_dir

    lines = [f"{path.name} geschrieben: {datetime.fromtimestamp(path.stat().st_mtime):%d.%m. %H:%M}"
             for path in (folder / LIVE_PAGE, folder / TEST_PAGE) if path.is_file()]
    source = find_input_dir()
    exports = sorted(Path(source).glob("*.csv"), key=lambda path: path.stat().st_mtime) if source else []
    if exports:
        lines.append(f"Neuester Export: {datetime.fromtimestamp(exports[-1].stat().st_mtime):%d.%m. %H:%M}")
    return lines


def run_compare():
    if str(REPO_DIR) not in sys.path:
        sys.path.insert(0, str(REPO_DIR))
    from pipeline.scripts.synced_folders import resolve_dashboard_dir

    folder = resolve_dashboard_dir(None)
    if folder is None:
        print("Kein Ordner CPLAN\\dashboard in der synchronisierten Bibliothek gefunden.")
        return 1
    if hasattr(sys.stdout, "reconfigure"):  # a title may hold a character the console cannot show
        sys.stdout.reconfigure(errors="replace")
    problems = compare(folder / LIVE_PAGE, folder / TEST_PAGE)
    if problems:
        problems += _times(folder)
    print("\n".join(problems) or "Beide Seiten sind gleich (bis auf die Uhrzeit der Erstellung).")
    return 1 if problems else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Prepare the Week Ahead flow for the flow factory.")
    parser.add_argument("--live", action="store_true", help=f"write {LIVE_PAGE} instead of {TEST_PAGE}")
    parser.add_argument("--ask", action="store_true", help="ask for the addresses again")
    parser.add_argument("--slice", type=int, default=SLICE, help="characters of an export per script call")
    parser.add_argument("--compare", action="store_true", help="compare the cloud page with the live one")
    args = parser.parse_args(argv)
    if args.compare:
        return run_compare()

    settings = ask_settings(LOCAL_DIR / "settings.json", args.ask)
    definition = fill(TEMPLATE.read_text(encoding="utf-8"), settings,
                      LIVE_PAGE if args.live else TEST_PAGE, args.slice)
    text = json.dumps(definition, separators=(",", ":"))
    (LOCAL_DIR / "flow.json").write_text(text, encoding="utf-8")
    clipboard_set(text)
    print(f"\n'{definition['displayName']}' liegt in der Zwischenablage.")
    print("Power Automate: 'ZZ Flow factory' > Ausfuehren > Feld definitionJson > Strg+V > Flow ausfuehren.")
    print("Der neue Flow steht danach unter 'Meine Flows', ausgeschaltet.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
