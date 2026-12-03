#!/usr/bin/env python3
"""The Week Ahead page: the CSV exports in, one fixed-name HTML page out.

Reads the same exports as the calendar workbook and the agent pack, through the
same `resolve_scope`, so the three cannot disagree about which activities
exist. No database and no server have to be up.

Written to one file, `WeekAhead.html`, overwritten on every run: one link that
is always current. It lands in the dashboard folder -- `--dashboard-dir`, else
`CPLAN_DASHBOARD_DIR`, else the one `CPLAN\\dashboard` folder in a synced
library (see `synced_folders`). Without one it goes to `<out>/coming-up/`,
where `<out>` is `--out-dir`, else `CPLAN_OUT_DIR`, else the OneDrive CPLAN
Output folder, else `pipeline/output` (see `process_cplan.resolve_output_root`).

The daily refresh calls `build()` as its fourth step and survives any failure
in it. Run on its own, this script fails loudly instead -- there the page is
the point.

Usage:
    python -m pipeline.scripts.report_coming_up
    python -m pipeline.scripts.report_coming_up --today 2026-12-02
    python -m pipeline.scripts.report_coming_up --input-dir C:\\tmp\\csv --out page.html
    python -m pipeline.scripts.report_coming_up --out-dir C:\\tmp\\deliveries
    python -m pipeline.scripts.report_coming_up --dashboard-dir C:\\tmp\\dashboard
"""

import argparse
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

PIPELINE_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = PIPELINE_DIR.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from pipeline.report import coming_up, coming_up_render                # noqa: E402
from pipeline.report.coming_up import build_data, coming_up_config, focus_window  # noqa: E402
from pipeline.scripts.process_cplan import (                            # noqa: E402
    OUTPUT_DIR,
    OUTPUT_ROOT_ENV,
    OutputRootError,
    find_input_dir,
    log,
    resolve_output_root,
)
from pipeline.scripts.report_calendar import resolve_scope              # noqa: E402
from pipeline.scripts.synced_folders import (                           # noqa: E402
    DASHBOARD_DIR_ENV,
    DashboardDirError,
    resolve_dashboard_dir,
)

OUTPUT_NAME = "WeekAhead.html"
# The name the page had before it moved to the dashboard folder; a copy left
# under it is named in the log, because nobody refreshes it any more.
LEGACY_OUTPUT_NAME = "CPLAN_coming-up.html"
# The exports the page is built from. The pack, channel and cluster exports
# can arrive on their own schedule; a fresh one of those must not make a stale
# activity export look current.
ACTIVITY_EXPORTS = ("internal", "external", "internal_archive", "external_archive")
PAGE_DIRNAME = "coming-up"
LOCAL_OUTPUT_DIR = OUTPUT_DIR / PAGE_DIRNAME


@dataclass
class BuildResult:
    path: Path
    iso_week: int
    focus_count: int
    later_count: int
    events: int = 0
    geb_in_events: int = 0


def export_date_of(files):
    """The day the newest export file was written, on this machine's clock.

    A page generated today from an export that stopped arriving last week is
    last week's data; this is the date the header has to show.
    """
    chosen = [path for key, path in files.items() if key in ACTIVITY_EXPORTS] or list(files.values())
    newest = max(Path(path).stat().st_mtime for path in chosen)
    return datetime.fromtimestamp(newest).date()


def resolve_page_dir(explicit=None, dashboard_dir=None):
    """The dashboard folder when there is one; else `<out>/coming-up`, created.

    The dashboard folder is found, never moved by `--out-dir`: like the agent's
    folder it is where people already look. `<out>` is decided by
    `process_cplan.resolve_output_root`, so without a dashboard folder the
    page and the agent-builder files still share one root.
    """
    dashboard = resolve_dashboard_dir(dashboard_dir)
    if dashboard is not None:
        return dashboard
    target = resolve_output_root(explicit) / PAGE_DIRNAME
    target.mkdir(parents=True, exist_ok=True)
    return target


def _older_copies(written):
    """Pages under the old name or in the old folder that this run did not write."""
    candidates = [written.parent / LEGACY_OUTPUT_NAME]
    try:
        old_dir = resolve_output_root(create=False) / PAGE_DIRNAME
        candidates += [old_dir / LEGACY_OUTPUT_NAME, old_dir / OUTPUT_NAME]
    except Exception:  # noqa: BLE001 - a hint only; the page is already written
        pass
    seen, out = set(), []
    for path in candidates:
        if path != written and path not in seen and path.is_file():
            seen.add(path)
            out.append(path)
    return out


def page_data(today=None, input_dir=None, geb_members=None):
    """The page's data object for `today`; None when the exports are unusable.

    Shared by the page and the agent pack, which ships the same data as the
    Week Ahead CSV -- one loader, so the two cannot disagree about which
    activities lie ahead. `resolve_scope` has already logged why when it
    returns None.
    """
    today = today or date.today()
    horizon = focus_window(today)
    input_dir = Path(input_dir) if input_dir else find_input_dir()
    args = argparse.Namespace(input_dir=str(input_dir),
                              geb_members=str(geb_members) if geb_members else None)
    scope, _ = resolve_scope(args, coming_up_config(horizon))
    if scope is None:
        return None
    generated = datetime.now()
    if today != generated.date():
        generated = datetime.combine(today, generated.time().replace(second=0, microsecond=0))
    # The files resolve_scope already read, by name: looking them up again
    # would print the input table a second time in the refresh window.
    read = {key: input_dir / name for key, name in scope.source_files}
    data = build_data(scope, horizon, generated, export_date_of(read))
    for complaint in coming_up_render.validate(data):
        log(f"  data: {complaint}")
    return data


def build(today=None, input_dir=None, geb_members=None, out=None, out_dir=None,
          dashboard_dir=None):
    """Write the page and say what it holds; None when the exports are unusable."""
    data = page_data(today=today, input_dir=input_dir, geb_members=geb_members)
    if data is None:
        return None
    horizon = focus_window(today or date.today())
    page = coming_up_render.render(coming_up_render.build_view(data))
    path = Path(out) if out else resolve_page_dir(out_dir, dashboard_dir) / OUTPUT_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf-8")
    # Leadership activities only: supporting activities are never counted.
    leaders = [a for a in data["activities"] if not a["support"]]
    focus = sum(1 for a in leaders if a["week"] == 0)
    coverage = data["coverage"]
    result = BuildResult(path=path, iso_week=horizon.weeks[0].iso_week,
                         focus_count=focus, later_count=len(leaders) - focus,
                         events=len(data["events"]), geb_in_events=coverage["geb_in_events"])
    split = "" if data["levels_available"] else ", without the GEB/GEB-1 split (no member list)"
    # Coverage is the figure the event design waits for: how much of the
    # leadership plan a pack reaches at all. It is printed every morning.
    events = f"{result.geb_in_events} in {result.events} event{'' if result.events == 1 else 's'}"
    log(f"Wrote {path} (week {result.iso_week}, "
        f"{result.focus_count} + {result.later_count} activities, {events}{split})")
    # The leadership cut happens in build_data now, after resolve_scope has
    # logged its own count, so the rows it drops are named here.
    left = coverage.get("left_out", 0)
    log(f"  {left} {'activity' if left == 1 else 'activities'} without GEB/GEB-1 "
        "outside any event left out")
    for title in coverage.get("undated_events", []):
        log(f"  event without a known pack span: {title}")
    for title, days in coverage.get("series", []):
        span = "pack has no end date" if days is None else f"pack runs {days} days"
        log(f"  series, not grouped ({span}): {title}")
    for title, count in coverage["packs_over_cap"]:
        log(f"  pack not grouped ({count} activities in the horizon, "
            f"cap {coming_up.MAX_EVENT_ACTIVITIES}): {title}")
    if not out:
        for old in _older_copies(path):
            log(f"  An older copy is still at {old} and is no longer refreshed -- "
                "move it to _to_delete.")
    return result


def build_parser():
    parser = argparse.ArgumentParser(description="Write the coming-up page from the CSV exports.")
    parser.add_argument("--today", type=date.fromisoformat, default=None,
                        help="the run date the focus week is computed from (YYYY-MM-DD)")
    parser.add_argument("--input-dir", type=Path, default=None,
                        help="folder of CSV exports (default: the OneDrive CPLAN Input folder)")
    parser.add_argument("--geb-members", type=Path, default=None,
                        help="member list (.xlsx or .csv) that splits GEB from GEB-1")
    parser.add_argument("--out", type=Path, default=None,
                        help=f"the page's own path, overriding --out-dir (default: "
                             f"the dashboard folder, else <out>\\{PAGE_DIRNAME}\\{OUTPUT_NAME})")
    parser.add_argument("--out-dir", type=Path, default=None,
                        help=(f"folder the deliveries go under; the page lands in "
                              f"{PAGE_DIRNAME}\\ inside it (default: {OUTPUT_ROOT_ENV}, else "
                              "OneDrive's CPLAN Output, else pipeline/output). Must exist. "
                              "Used only when there is no dashboard folder."))
    parser.add_argument("--dashboard-dir", type=Path, default=None,
                        help=(f"the dashboard folder the page goes to (default: "
                              f"{DASHBOARD_DIR_ENV}, else the one CPLAN\\dashboard folder in a "
                              "synced library). Must exist."))
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        result = build(today=args.today, input_dir=args.input_dir,
                       geb_members=args.geb_members, out=args.out, out_dir=args.out_dir,
                       dashboard_dir=args.dashboard_dir)
    except (DashboardDirError, OutputRootError) as exc:
        log(str(exc))
        return 1
    return 0 if result else 1


if __name__ == "__main__":
    raise SystemExit(main())
