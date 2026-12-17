"""Both versions of the Week Ahead page over the same exports.

`python_page` runs the real pipeline, `cloud_page` the generated Office Script in
node, sliced as the flow slices it. The exports are synthetic and deliberately
awkward: every shape the Python reader handles that a second implementation could
get wrong.
"""

import json
import random
import shutil
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from tests.report_fixtures import EXTERNAL_HEADER, HIDE_HEADER, INTERNAL_HEADER, PACK_HEADER

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "pipeline" / "cloud" / "week-ahead.office-script.ts"
PAGE = REPO / "pipeline" / "cloud" / "week-ahead.page.html"
RUNNER = Path(__file__).with_name("cloud_script_runner.mjs")
NODE = shutil.which("node")
ZURICH = ZoneInfo("Europe/Zurich")
NAMES = {
    "internal": "InternalCommunicationActivities.csv",
    "external": "ExternalCommunicationActivities.csv",
    "internal_archive": "InternalCommunicationActivitiesArchive.csv",
    "external_archive": "ExternalCommunicationActivitiesArchive.csv",
}
PACKS = "CommunicationPacks.csv"

PEOPLE = [f"Placeholder-{i:02d}, {name}" for i, name in enumerate(
    ("Anna", "Bernd", "Clara", "Dilan", "Elif", "Fabio", "Greßta", "Hügo", "Inés", "Jonas"))]
MEMBERS = [["email", "name", "level"],
           ["p0@example.invalid", "Placeholder-00, Anna", "BoD"],
           ["p1@example.invalid", "someone written differently", ""],
           ["", "Clara Placeholder-02", "GEB"],
           ["", "", ""],
           ["p6@example.invalid", "GRESSTA PLACEHOLDER-06", "geb"]]


def lookup(*values):
    return json.dumps([{"@odata.type": "#x", "Id": i, "Value": v} for i, v in enumerate(values)],
                      ensure_ascii=False)


def persons(rng, count):
    chosen = rng.sample(range(len(PEOPLE)), count)
    form = rng.randrange(4)
    if form == 0:
        return "<p>" + "; ".join(PEOPLE[i] for i in chosen) + "</p>"
    people = [{"Claims": f"i:0#.f|membership|P{i}@example.invalid", "DisplayName": PEOPLE[i]} for i in chosen]
    if form == 1 and people:
        people[0]["Email"] = f"p{chosen[0]}@example.invalid"
    if form == 2:
        people.insert(0, {"Claims": "i:0#.f|membership|nobody@example.invalid", "DisplayName": ""})
    return json.dumps(people, ensure_ascii=False)


def write_date(rng, moment):
    form = rng.randrange(6)
    if form == 0:
        return moment.strftime("%d.%m.%Y %H:%M")
    if form == 1:
        return moment.strftime("%d.%m.%Y")
    if form == 2:
        return moment.strftime("%Y-%m-%d")
    if form == 3:
        return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if form == 4:
        return moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S+00:00")
    return moment.astimezone(timezone(timedelta(hours=-5))).isoformat()


TITLES = ["Quarterly update", "Say \"yes\" & <no>", "Line one\nline two", "Semi; colon, comma",
          "Umlaut ü ß €", "Emoji \U0001f680 launch", "  padded  ", "None", "", "It's {{ not }} a slot",
          "$& and $1", "Tab\tand\x0bcontrol", "constructor", "</script><b>x</b>"]
TEXTS = ["<p>Plain</p><p>Two&nbsp;words</p>", "A&amp;B &#8211; &uuml;ber &euro;5 &#58; &#x27;q&#x27;", "&ampno &notit; &unknown;",
         "<div>One<br/>two<br >three</div>", "", "nan", "x &#150; y &#0; z", "Zero​width   space"]
REGIONS = ["", lookup("All"), lookup("APAC:Japan", "Zurich"), lookup("EMEA:London", "UK"), lookup("Atlantis"),
           lookup("Switzerland:Basel"), "Americas", lookup("EMEA:Nowhere"), "japan; US"]
SIZES = ["", "999", "1000", "49,999", "100000", "100001", "10–50k", "< 1'000", "> 100K", "4200.75", "many"]
PRIORITIES = ["1 - Share price sensitive", "2 - Strategic", "3", "Medium", "", "0 - odd", "1 -  ", lookup("4 - Other")]
ZONES = ["", lookup("European Central Time - GMT+1:00"), lookup("Middle East Time - GMT+3:30"),
         lookup("India Standard Time - GMT+5:30"), lookup("Eastern Standard Time"), "Nowhere Time",
         "America/New_York", lookup("Near East Time", "European Central Time")]
PACK_IDS = ["CP-1", "cp-2 ", "CP-3", "CP-4", "CP/5", "CP 5", "CP-6", "CP-404", ""]


def exports(seed, today, rows=240, spread=(-40, 60), bulk_edit=False):
    """{file name: csv text} for one seed. `bulk_edit`: every row was last changed at the same moment."""
    rng = random.Random(seed)
    files, used = {}, []
    modified = datetime(2026, 1, 1, 8, tzinfo=ZURICH)
    for key, name in NAMES.items():
        if key == "external_archive" and seed % 3 == 0:
            continue
        internal = key.startswith("internal")
        header = list(INTERNAL_HEADER if internal else EXTERNAL_HEADER)
        header += ["Region#Id", "Channel@odata.type", "Title"]  # noise, and a repeated name
        body = []
        for number in range(rows if "archive" not in key else rows // 3):
            start = datetime.combine(today, datetime.min.time(), ZURICH) + timedelta(
                days=rng.choice([rng.randrange(*spread), rng.randrange(*spread), rng.randrange(-2, 30)] if spread == (-40, 60)
                                else [rng.randrange(*spread)]),
                hours=rng.choice([0, 0, 7, 9, 13, 23]), minutes=rng.choice([0, 30]))
            end = start + timedelta(days=rng.choice([0, 0, 0, 1, 6, 45, -3]))
            tracking = f"{rng.choice(['AB', 'CP', 'XY'])}-{rng.randrange(1, 8)}-{rng.randrange(10**6)}-{number}-EMI"
            if used and rng.random() < .08:
                tracking = rng.choice(used)
            used.append(tracking)
            if rng.random() < .03:
                tracking = ""
            step = timedelta(minutes=rng.randrange(1, 90))
            modified += timedelta(0) if bulk_edit else step
            row = {
                "ID": number, "Tracking ID": tracking, "Title": rng.choice(TITLES), "Activity": rng.choice(TEXTS),
                "Target audience": rng.choice(["All staff", "N/A", lookup("Clients", "Media")]),
                "Business Division": rng.choice(["", lookup("Division A"), lookup("Division A", "Division B")]),
                "Region": rng.choice(REGIONS),
                "Channel": rng.choice([lookup("Email"), "Intranet|98cdf24c-ab69-472e-ada6-166e99a93a8d", "", "{broken"]),
                "Priority": rng.choice(PRIORITIES), "Strategic Objectives": rng.choice(["Objective", "NULL"]),
                "Lead": json.dumps({"DisplayName": rng.choice(PEOPLE), "Claims": "x"}, ensure_ascii=False),
                "Lead Team": rng.choice(["Team, with comma", lookup("Team B"), ""]),
                "Start date": rng.choice(["", "soon"]) if rng.random() < .04 else write_date(rng, start),
                "End date": "" if rng.random() < .2 else write_date(rng, end),
                "Created": "" if rng.random() < .1 else write_date(rng, start - timedelta(
                    days=rng.randrange(0, 40), hours=rng.randrange(24))),
                "Modified": modified.strftime("%Y-%m-%dT%H:%M:%S+01:00"),
                "Communication pack:C": rng.choice(PACK_IDS) if rng.random() < .5 else "",
                "Communication pack": rng.choice(["", "Pack as the activity names it"]),
                "Campaign": rng.choice(["", "Campaign one"]),
                "BOD*GEB": persons(rng, rng.choice([1, 1, 2, 3])) if rng.random() < .45 else "",
                "Audience": "external", "Time zone": rng.choice(ZONES),
                "Other seinor executives": "",
                HIDE_HEADER: rng.choice(["FALSE", "FALSE", "", "False", "FALSE", "FALSE", "TRUE", "Ja"]),
                "Estimated audience size": rng.choice(SIZES), "Region#Id": "7", "Channel@odata.type": "#x",
            }
            body.append([row.get(column, "") for column in header])
        files[name] = to_csv(header, body, rng.choice([",", ";"]), rng.choice(["\n", "\r\n"]), seed % 2 == 0)
    if seed % 4 != 3:
        packs = []
        for number, (cpid, length) in enumerate([("CP-1", 3), ("CP-2", 20), ("CP-3", 200), ("CP-4", None),
                                                 ("CP/5", 10), ("CP 5", 10), ("CP-6", ""), ("CP-1", 400), ("", 2)]):
            start = datetime.combine(today, datetime.min.time(), ZURICH)
            packs.append({
                "LTID": cpid, "Title": rng.choice(["Results & outlook", "", f"Pack {number}"]),
                "Campaing/Event lead": rng.choice(PEOPLE), "Lead team": lookup("Team B"),
                "Start date/time": "" if length == "" else write_date(rng, start),
                "End date/time": "" if length in (None, "") else write_date(rng, start + timedelta(days=length)),
                "Brief details": rng.choice(TEXTS), "Modified": f"2026-0{number % 8 + 1}-01"})
        files[PACKS] = to_csv(PACK_HEADER, [[p.get(c, "") for c in PACK_HEADER] for p in packs], ",", "\n", False)
    return files


def to_csv(header, rows, delimiter, newline, bom):
    def cell(value):
        text = str(value)
        return '"' + text.replace('"', '""') + '"'
    lines = [delimiter.join(cell(v) for v in row) for row in [header] + rows]
    lines.insert(2, "")
    return ("﻿" if bom else "") + newline.join(lines) + newline


def run_calls(calls, script=SCRIPT):
    done = subprocess.run([NODE, "--no-warnings", str(RUNNER)], capture_output=True, text=True, encoding="utf-8",
                          input=json.dumps({"script": str(script), "calls": calls}), check=True)
    return json.loads(done.stdout)


def call(mode, **values):
    order = ("now", "source", "text", "last", "state", "parts", "exportedAt", "packs", "template")
    unknown = set(values) - set(order)
    assert not unknown, unknown
    return [mode] + [values.get(name) for name in order]


def cloud_page(files, now, exported, members=None, slice_size=20_000):
    """The page the script writes. UTF-16 slicing, as Power Automate counts characters."""
    stamp = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.1234567Z")
    written = exported.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    parts = []
    for key, name in NAMES.items():
        if name not in files:
            continue
        units = files[name].encode("utf-16-le")
        total, position, state = len(units) // 2, 0, ""
        while position < total:
            text = units[2 * position:2 * (position + slice_size)].decode("utf-16-le", "replace")
            answer = run_calls([{"workbook": members, "args": call(
                "reduce", now=stamp, source=key, text=text, last=position + slice_size >= total,
                state=state, exportedAt=written)}])[0]
            assert "error" not in answer, answer
            parts.append(answer["result"]["rows"])
            state = answer["result"]["state"]
            assert answer["result"]["consumed"] > 0
            position += answer["result"]["consumed"]
    packs = ""
    if PACKS in files:
        packs = run_calls([{"workbook": members, "args": call("packs", text=files[PACKS])}])[0]["result"]["rows"]
    answer = run_calls([{"workbook": members, "args": call(
        "render", now=stamp, text="[" + ",".join(parts) + "]", packs=packs,
        template=PAGE.read_text(encoding="utf-8"))}])[0]
    assert "error" not in answer, answer
    return answer["result"]


def python_page(files, now, exported, directory, monkeypatch, members=None):
    """The page the pipeline writes, at a fixed moment."""
    import csv
    import os

    from pipeline.scripts import report_coming_up

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (directory / name).write_bytes(text.encode("utf-8"))
        os.utime(directory / name, (exported.timestamp(),) * 2)
    listed = None
    if members:
        listed = directory / "members.csv"
        with listed.open("w", newline="", encoding="utf-8") as handle:
            csv.writer(handle).writerows(row for row in members if any(row))

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.replace(tzinfo=None)

    monkeypatch.setattr(report_coming_up, "datetime", Clock)
    monkeypatch.setattr("pipeline.report.membership.default_path", lambda _directory: None)
    out = directory / "page.html"
    result = report_coming_up.build(today=date(now.year, now.month, now.day), input_dir=directory,
                                    geb_members=listed, out=out)
    assert result is not None
    return out.read_text(encoding="utf-8")
