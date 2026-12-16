#!/usr/bin/env python3
"""Fill the agent pack's flow definition and put it on the clipboard for the flow factory.

The sibling of prepare_cloud_flow.py. It uses the answers that script saved, and asks for
one more: the code view of the action that runs the script `CPLAN Agent Pack`
(pipeline/cloud/AGENT_PACK.md).

The test flow writes to CPLAN/cloud/agent-test, where no agent reads. Only --live writes
to CPLAN/agent.

Usage:
    python pipeline/scripts/prepare_agent_flow.py            the test flow
    python pipeline/scripts/prepare_agent_flow.py --live     the flow that feeds the agent
    python pipeline/scripts/prepare_agent_flow.py --ask      ask for the script again
    python pipeline/scripts/prepare_agent_flow.py --compare  are the test files the agent's files?
"""

import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[2]
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from pipeline.scripts import prepare_cloud_flow as base  # noqa: E402

TEMPLATE = REPO_DIR / "pipeline" / "cloud" / "agent-pack.flow.json"
TEST_FOLDER, LIVE_FOLDER = "agent-test", "agent"
FILES = ("01-summary.txt", "02-glossary.txt", "03-data-quality.txt", "04-calendar.csv", "05-activities.csv",
         "06-breakdowns.csv", "07-packs.csv", "08-periods.csv", "09-week-roster.csv", "10-week-ahead.csv")
# Same rows, but the flow joins them in the exports' order.
ANY_ORDER = ("05-activities.csv", "07-packs.csv")
QUESTION = ("Probe-Flow 'ZZ CPLAN Agent Probe': Aktion 'Skript ausfuehren' anklicken, Reiter 'Codeansicht', "
            "alles kopieren.")


def fill(template, settings, live, slice_size=base.SLICE):
    cplan = settings["dashboard"].rsplit("/", 1)[0]
    folder = f"{cplan}/{LIVE_FOLDER}" if live else f"{cplan}/{base.CLOUD_FOLDER}/{TEST_FOLDER}"
    filled = base.fill(template.replace("__AGENT_FOLDER__", folder), {**settings, "run_script": settings["agent_script"]},
                       base.LIVE_PAGE if live else base.TEST_PAGE, slice_size)
    return filled


def ask_settings(path, again=False, ask=input, read=base.clipboard_get):
    settings = base.ask_settings(path, ask=ask, read=read) if not _answered(base.load_settings(path)) \
        else base.load_settings(path)
    if "agent_script" in settings and not again:
        return settings
    print(f"\n{QUESTION}")
    while True:
        ask("   Kopiert? Dann hier Enter druecken. ")
        try:
            settings["agent_script"] = base.parse_run_script(read())["run_script"]
            break
        except base.AnswerError as error:
            print(f"   {error}")
    path.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    print("   Gespeichert (nur auf diesem Rechner).")
    return settings


def _answered(settings):
    return all(key in settings for _, key, _ in base.QUESTIONS)


# ---------------------------------------------------------------- comparing the two folders
def _content(path):
    text = path.read_bytes().decode("utf-8").replace("\r\n", "\n")
    if path.name == "10-week-ahead.csv":  # the minute it was written
        text = re.sub(r"(\d{4}-\d{2}-\d{2})T\d{2}:\d{2}(?=,[01]\n)", r"\1", text)
    if path.name in ANY_ORDER:
        rows = list(csv.reader(io.StringIO(text)))
        return rows[:1] + sorted(rows[1:])
    return text.splitlines()


def compare(live, cloud):
    """What differs between the agent's folder and the test folder, one line a file."""
    days = []
    for folder in (live, cloud):
        summary = folder / FILES[0]
        found = re.search(r"Data as of (\S+)", summary.read_text(encoding="utf-8")) if summary.is_file() else None
        if not found:
            return [f"{FILES[0]} fehlt in {folder}"]
        days.append(found.group(1))
    if days[0] != days[1]:
        return [f"Nicht vergleichbar: {live.name} ist vom {days[0]}, {cloud.name} vom {days[1]}. "
                "Beide am selben Tag erzeugen."]
    problems = []
    for name in FILES:
        absent = [folder.name for folder in (live, cloud) if not (folder / name).is_file()]
        if absent:
            problems.append(f"{name}: fehlt in {' und '.join(absent)}")
            continue
        one, two = _content(live / name), _content(cloud / name)
        if one != two:
            differ = sum(a != b for a, b in zip(one, two)) + abs(len(one) - len(two))
            problems.append(f"{name}: {differ} Zeilen verschieden ({len(one)} gegen {len(two)} Zeilen)")
    return problems


def run_compare():
    from pipeline.scripts.synced_folders import resolve_dashboard_dir

    dashboard = resolve_dashboard_dir(None)
    if dashboard is None:
        print("Kein Ordner CPLAN\\dashboard in der synchronisierten Bibliothek gefunden.")
        return 1
    problems = compare(dashboard.parent / LIVE_FOLDER, dashboard.parent / base.CLOUD_FOLDER / TEST_FOLDER)
    print("\n".join(problems) or "Alle zehn Dateien sind gleich.")
    return 1 if problems else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Prepare the agent pack's flow for the flow factory.")
    parser.add_argument("--live", action="store_true", help=f"write to CPLAN/{LIVE_FOLDER}, where the agent reads")
    parser.add_argument("--ask", action="store_true", help="ask for the script again")
    parser.add_argument("--slice", type=int, default=base.SLICE, help="characters of an export per script call")
    parser.add_argument("--compare", action="store_true", help="compare the test folder with the agent's")
    args = parser.parse_args(argv)
    if args.compare:
        return run_compare()

    settings = ask_settings(base.LOCAL_DIR / "settings.json", args.ask)
    definition = fill(TEMPLATE.read_text(encoding="utf-8"), settings, args.live, args.slice)
    text = json.dumps(definition, separators=(",", ":"))
    (base.LOCAL_DIR / "agent-flow.json").write_text(text, encoding="utf-8")
    base.clipboard_set(text)
    print(f"\n'{definition['displayName']}' liegt in der Zwischenablage.")
    print("Power Automate: 'ZZ Flow factory' > Ausfuehren > Feld definitionJson > Strg+V > Flow ausfuehren.")
    print("Der neue Flow steht danach unter 'Meine Flows', ausgeschaltet.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
