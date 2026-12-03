"""Agent pack: the calendar report in a shape a retrieval agent can read.

Reads the same CSV exports as `report_calendar.py`, through the same scope
resolution, and writes the figures as plain text and CSV instead of as a
styled workbook -- over a scope wider by two filters, with every row saying
whether the workbook holds it. Why this is a different artefact rather than a
second sheet is in `pipeline/report/agent_pack.py`'s module docstring.

Usage:
    python pipeline/scripts/build_agent_pack.py
    python pipeline/scripts/build_agent_pack.py --year 2026
    python pipeline/scripts/build_agent_pack.py --from 2026-01-01 --to 2026-06-30
    python pipeline/scripts/build_agent_pack.py --out-dir /path/to/folder
    python pipeline/scripts/build_agent_pack.py --agent-dir /path/to/CPLAN/agent
    python pipeline/scripts/build_agent_pack.py --skills

Takes the same period flags as the report, which is what keeps the two about
the same year. Only the period: the pack keeps the deprioritised bucket and the
catch-all-only rows that the report plans past, so its totals are larger by
design. `in_report = Yes` in the activities file reproduces the workbook.

Where it writes, and why only there:

  <agent folder>             the knowledge files, 01-18 -- what the agent is
                             grounded on, and the one copy of them
  <out>\\agent-builder\\       what is pasted or read: instructions, description,
                             starter prompts, README, and the answer key
  <out>\\skills\\              with --skills only: the three skill archives,
                             their instructions and the evaluation set

`<out>` is `--out-dir`, else `CPLAN_OUT_DIR`, else OneDrive's CPLAN `Output`
(see `process_cplan.resolve_output_root`). Without an agent folder the
knowledge files go to `<out>\\agent-builder\\upload\\` instead, to be uploaded
by hand.
"""

import os
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PIPELINE_DIR = SCRIPT_DIR.parent
REPO_DIR = PIPELINE_DIR.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from pipeline.report import agent_builder, agent_pack              # noqa: E402
from pipeline.report import week_ahead_data                        # noqa: E402
from pipeline.scripts import report_coming_up                      # noqa: E402
from pipeline.scripts.process_cplan import (                       # noqa: E402
    OUTPUT_ROOT_ENV,
    OutputRootError,
    log,
    print_banner,
    resolve_output_root,
)
from pipeline.scripts.report_calendar import (                     # noqa: E402
    CONFIG,
    build_parser,
    resolve_config,
    resolve_scope,
)

BUILDER_DIRNAME = "agent-builder"
SKILLS_DIRNAME = "skills"


def resolve_builder_output_dir(explicit=None):
    """`<out>/agent-builder`, created: the paste-in files and the answer key."""
    target = resolve_output_root(explicit) / BUILDER_DIRNAME
    target.mkdir(parents=True, exist_ok=True)
    return target


def resolve_skills_output_dir(explicit=None):
    """`<out>/skills`, created: the skill delivery, built only on request."""
    target = resolve_output_root(explicit) / SKILLS_DIRNAME
    target.mkdir(parents=True, exist_ok=True)
    return target


# The folder the agent's knowledge is synced from, which is not a folder this
# repository can name. It sits in a synced document library -- beside OneDrive
# rather than inside it -- under a tenant and a site that differ per machine,
# per person and per agent, so the path cannot be written down here and a
# hardcoded one would be wrong on every machine but one.
#
# Its *shape* can be written down: two named segments at the end of a path,
# created by hand by whoever wants the agent fed from it. Creating that folder
# is the whole instruction, and it is one the operator gives in Explorer
# without touching a config file.
AGENT_DIR_ENV = "CPLAN_AGENT_DIR"
AGENT_DIR_TAIL = Path("CPLAN") / "agent"

# Its own exit code, because "the pack was not built" and "the pack was built
# and the agent's folder was not written" ask for different things from
# whoever reads it, and the launcher's advice for the first ("the export has
# not landed yet") sends the operator looking in the wrong folder for the
# second. Not 1, which is a failed run, and not 2, which argparse already uses
# for a mistyped flag.
MIRROR_MISSING_EXIT = 3


def find_agent_dirs():
    """Every `CPLAN\\agent` folder under the user profile, sorted.

    Searched one and two folders deep, which is where both layouts put it: a
    synced library lands at `<profile>\\<tenant>\\<site> - <library>\\`, and the
    OneDrive the exports already use is one level shallower. Deeper than that
    is not guessed at -- `--agent-dir` names it instead, and the run says so.

    Nothing is created, and nothing inside the checkout counts: a repository
    that one day grows an `agent/` folder must not silently become the
    destination for a knowledge upload.
    """
    home = Path.home()
    tail = AGENT_DIR_TAIL.as_posix()
    found = []
    for depth in ("*", "*/*"):
        for path in home.glob(f"{depth}/{tail}"):
            if path.is_dir() and REPO_DIR not in path.parents and path not in found:
                found.append(path)
    return sorted(found)


def named_agent_dir(explicit=None):
    """The folder the operator named -- by flag, then by environment."""
    named = explicit or os.environ.get(AGENT_DIR_ENV)
    return Path(named).expanduser() if named else None


def resolve_agent_dir(explicit=None):
    """Where the agent reads its knowledge, or None -- with the reason said out loud.

    A named folder that is not there is an error rather than a fallback: the
    operator asked for that folder, and a run that quietly writes elsewhere
    hands them a folder that looks maintained and holds last week's figures.
    A folder that was never named is not an error at all -- nothing was asked
    for -- and the run says how to ask.

    Two candidates end the same way as a named folder that is missing.
    Guessing between them would feed an agent nobody meant to feed, and the
    wrong knowledge in the right place is not visible from either folder.
    """
    named = named_agent_dir(explicit)
    if named:
        if named.is_dir():
            return named
        log(f"The agent folder {named} does not exist, so no knowledge was written. "
            "Create it, or name another one.")
        return None

    found = find_agent_dirs()
    if len(found) == 1:
        return found[0]
    if not found:
        log(f"No {AGENT_DIR_TAIL} folder under {Path.home()}.")
        log(f"  Create that folder in your synced library, or name it with "
            f"--agent-dir / {AGENT_DIR_ENV}.")
        return None
    log(f"{len(found)} agent folders found, so none was written to:")
    for path in found:
        log(f"  {path}")
    log(f"  Name the one you mean with --agent-dir or {AGENT_DIR_ENV}.")
    return None


def knowledge_target(explicit, builder_dir):
    """`(folder, exit_code)`: where this run's knowledge goes, or None.

    The agent's own folder when there is exactly one. With none anywhere --
    nothing was asked for -- it is `upload/` beside the paste-in files, for a
    hand upload. A named folder that is missing, or two candidates, write
    nothing at all: the operator meant a particular folder, and a second copy
    somewhere else is exactly the duplicate this delivery exists to avoid.
    """
    agent_dir = resolve_agent_dir(explicit)
    if agent_dir is not None:
        return agent_dir, 0
    if named_agent_dir(explicit) or find_agent_dirs():
        return None, MIRROR_MISSING_EXIT
    upload_dir = builder_dir / agent_builder.UPLOAD_DIRNAME
    upload_dir.mkdir(parents=True, exist_ok=True)
    log(f"  The knowledge files go to {upload_dir} instead, for a hand upload.")
    return upload_dir, 0


def build_pack_parser():
    """The report's own parser, with `--out` naming a folder instead of a workbook."""
    # `--out-dir` is the name every CPLAN command shares; `--out` stays as its
    # alias because the launcher has always passed it.
    parser = build_parser(out_option=False)
    parser.add_argument("--out-dir", "--out", dest="out", default=None,
                        help=(f"Folder the deliveries go under (default: "
                              f"{OUTPUT_ROOT_ENV}, else OneDrive's CPLAN Output, "
                              "else pipeline/output). Must exist."))
    parser.add_argument("--agent-dir",
                        help=(f"The agent's knowledge folder (default: the "
                              f"{AGENT_DIR_TAIL} folder under your user profile, when "
                              f"exactly one exists)"))
    parser.add_argument("--skills", action="store_true",
                        help=("Also write the skill delivery (three archives, their "
                              "instructions, the evaluation set) to <out>/skills"))
    parser.description = "Generate the agent pack from the CSV exports"
    return parser


def week_ahead_csv(args):
    """The Week Ahead page's data as CSV text, for the agent's Week Ahead tool.

    Built from the page's own scope -- four weeks from today, leadership only --
    through the page's own loader, so the agent's table and workbook hold the
    page's rows. Never fatal: without it the agent says it has no Week Ahead
    data, and every other answer is unchanged. Returns None then, and the
    knowledge folder's sweep removes yesterday's file: a step that fails today
    must not leave yesterday's rows under today's summary, where nothing would
    say they are a day old.
    """
    try:
        data = report_coming_up.page_data(input_dir=getattr(args, "input_dir", None),
                                          geb_members=getattr(args, "geb_members", None))
    except Exception as exc:  # noqa: BLE001 - one optional file must not stop the pack
        log(f"no Week Ahead data: {type(exc).__name__}: {exc}")
        return None
    if data is None:
        log("no Week Ahead data: the coming-up page could not be built from these exports")
        return None
    text, rows = week_ahead_data.csv_text(data)
    log(f"Week Ahead data: {rows} rows for weeks "
        f"{data['weeks'][0]['iso_week']}-{data['weeks'][-1]['iso_week']}")
    return text


def _listing(folder, names, notes=None):
    notes = notes or {}
    for name in names:
        path = folder / name
        size = path.stat().st_size / 1024 if path.exists() else 0
        note = notes.get(name, "")
        log(f"  {name:<40} {size:>8.1f} KB  {note}".rstrip())


def main(argv=None):
    parser = build_pack_parser()
    args = parser.parse_args(argv)
    config = resolve_config(CONFIG, args, parser)

    print_banner("CPLAN Agent Pack")
    log(f"Period: {config.period_label()}")

    # The output folder is checked before anything is read: a mistyped one is
    # the operator's to fix, and finding out after a minute of loading is a
    # minute nobody needed to spend.
    try:
        builder_dir = resolve_builder_output_dir(args.out)
    except OutputRootError as error:
        log(f"ERROR: {error}")
        return 1

    # The workbook plans and the pack answers questions, so they want different
    # scopes: priority 4 is the bucket nobody plans against, and the objectives
    # filter drops rows tagged with nothing but the catch-all. Both belong in a
    # planning instrument and neither belongs in front of someone asking which
    # deprioritised activities are coming up. `report_config` is kept so every
    # row can still say whether the workbook would have held it.
    report_config = config
    config = agent_pack.pack_config(config)
    scope, config = resolve_scope(args, config, unbounded_by_design=True)
    if scope is None:
        return 1
    if report_config.exclude_priorities or report_config.exclude_objectives:
        log("Pack scope is wider than the workbook's: "
            f"priorities {report_config.exclude_priorities or 'none'} and "
            f"objectives {report_config.exclude_objectives or 'none'} are kept "
            "here and marked with in_report=No")

    # Everything is built before anything is written. A step that fails here
    # fails before the agent's folder is touched, and the agent keeps
    # yesterday's complete set rather than half of today's.
    files = agent_pack.pack_files(scope, config, report_config=report_config)
    week_ahead = week_ahead_csv(args)
    if week_ahead is not None:
        files[agent_pack.WEEK_AHEAD_CSV_NAME] = week_ahead
    knowledge = agent_builder.knowledge_files(files)

    agent_builder.write_paste_items(builder_dir, scope, config)
    log("")
    log(f"{builder_dir}  -- paste these, never upload them")
    _listing(builder_dir,
             (agent_builder.INSTRUCTIONS_NAME, agent_builder.DESCRIPTION_NAME,
              agent_builder.STARTER_PROMPTS_NAME, agent_builder.README_NAME,
              agent_pack.CHECKLIST_NAME),
             {agent_builder.INSTRUCTIONS_NAME:
                  f"paste into Instructions -- replace {agent_pack.ORGANISATION_PLACEHOLDER}",
              agent_builder.DESCRIPTION_NAME: "paste into Description",
              agent_builder.STARTER_PROMPTS_NAME: "one prompt per line",
              agent_builder.README_NAME: "these steps, in order",
              agent_pack.CHECKLIST_NAME: "ANSWER KEY -- not uploaded, not pasted"})

    if args.skills:
        skills_dir = resolve_skills_output_dir(args.out)
        agent_pack.write_skills(files, scope, config, skills_dir)
        log("")
        log(f"{skills_dir}  -- the skill delivery (--skills)")
        _listing(skills_dir,
                 (agent_pack.SKILL_ZIP_NAME, agent_pack.BRAND_SKILL_ZIP_NAME,
                  agent_pack.DASHBOARD_SKILL_ZIP_NAME, agent_pack.INSTRUCTIONS_NAME,
                  agent_pack.EVALUATION_NAME, agent_pack.CHECKLIST_NAME),
                 {agent_pack.SKILL_ZIP_NAME: "the data as a skill package",
                  agent_pack.BRAND_SKILL_ZIP_NAME: "the chart rules -- re-upload only when they change",
                  agent_pack.DASHBOARD_SKILL_ZIP_NAME: "the named boards -- re-upload only when a board changes",
                  agent_pack.INSTRUCTIONS_NAME: "the agent's Instructions -- replace <ORGANISATION>",
                  agent_pack.EVALUATION_NAME: "import under Evaluate (safe: never grounded on)",
                  agent_pack.CHECKLIST_NAME: "ANSWER KEY -- do NOT upload as knowledge"})

    # Last, after the files a person reads are written and reported, so a
    # knowledge folder that cannot be written costs the operator a line of
    # output rather than the run.
    log("")
    target, code = knowledge_target(args.agent_dir, builder_dir)
    if target is None:
        log("No knowledge was written. The agent keeps the files it already holds.")
        return code
    written, removed = agent_builder.write_knowledge(knowledge, target)
    log(f"{target}")
    log(f"  {len(written):>3} knowledge files written -- what the agent is grounded on")
    if removed:
        # Named rather than counted: a removal is the only thing this step does
        # that the operator cannot undo by running it again.
        log(f"  {len(removed):>3} superseded by this run, removed: {', '.join(removed)}")
    stale = builder_dir / agent_builder.UPLOAD_DIRNAME
    if target != stale and stale.is_dir() and any(
            agent_builder.MIRRORED_NAME.match(p.name) for p in stale.iterdir()):
        log(f"  {stale} still holds an older set from before the agent folder was "
            "used. Nothing writes it any more -- delete it, so nobody uploads it.")
    return code


if __name__ == "__main__":
    sys.exit(main())
