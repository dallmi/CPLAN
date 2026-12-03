#!/usr/bin/env python3
"""Daily workflow glue: run the CSV pipeline, sync into the database, export the snapshot.

One command for the daily refresh:
  1. `process_cplan.main()` reads the source CSV export and writes
     `pipeline/output/communications.parquet`.
  2. `sync_snapshot.sync_parquet()` upserts that parquet into the CPLAN database:
     source wins, conflicts are recorded, nothing is ever deleted (binding policy —
     see `pipeline/api/sync_snapshot.py`).
  3. `build_studio_standalone.build()` exports the read-only standalone studio
     from the now-current database into the dashboard folder. Non-fatal: the
     refresh has done its job once the database is current.
  4. `report_coming_up.build()` writes the Week Ahead page (WeekAhead.html)
     into the same dashboard folder, from the same CSV exports step 1 read.
     Non-fatal, for the same reason as step 3.
  5. `build_agent_pack.main()` rebuilds the agent pack, Week Ahead data
     included, and mirrors it into the agent's folder -- so the agent's "next
     week" is as fresh as the page's. Non-fatal, for the same reason.

Activities created directly in the studio (no `legacy_sp_id`) are never touched by the
sync and keep running alongside the mirrored SharePoint rows — parallel operation until
the corp system migrates onto CPLAN.

Usage:
    python -m pipeline.scripts.daily_refresh                    # all five steps
    python -m pipeline.scripts.daily_refresh --skip-pipeline    # sync + export only
    python -m pipeline.scripts.daily_refresh --skip-standalone  # no standalone export
    python -m pipeline.scripts.daily_refresh --skip-coming-up   # no coming-up page
    python -m pipeline.scripts.daily_refresh --skip-agent-pack  # no agent pack
    python -m pipeline.scripts.daily_refresh --out-dir X:\\out   # deliveries under X:\\out

`--out-dir` (or `CPLAN_OUT_DIR`) moves the agent-builder files of step 5 under
one folder -- and the Week Ahead page too on a machine without a dashboard
folder. The two synced library folders, `CPLAN\\agent` and `CPLAN\\dashboard`,
are found rather than moved; `CPLAN_AGENT_DIR` and `CPLAN_DASHBOARD_DIR` name
them when the search cannot. The working data of steps 1-3 stays where the
pipeline reads it.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Callable

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from pipeline.api.import_snapshot import resolve_database_url
from pipeline.api.setup_backend import default_settings_path
from pipeline.api.sync_snapshot import SyncReport, format_report, sync_parquet

PIPELINE_DIR = Path(__file__).resolve().parent.parent  # pipeline/scripts/ -> pipeline/
DEFAULT_PARQUET = PIPELINE_DIR / "output" / "communications.parquet"


def _banner(title: str) -> None:
    print()
    print(f"=== {title} ===")


def _default_pipeline_main() -> Callable[[], None]:
    """Lazily resolve `process_cplan.main`.

    Kept as its own function (rather than inlined into `run_pipeline_step`) purely so
    tests can monkeypatch just this import step to simulate a missing dependency,
    deterministically, regardless of whether `pandas`/`duckdb` actually happen to be
    installed in the environment running the test.
    """
    from pipeline.scripts.process_cplan import main as pipeline_main

    return pipeline_main


def run_pipeline_step(pipeline_main: Callable[[], None] | None = None) -> bool:
    """Run the snapshot pipeline's `main()` in-process. Returns True on success.

    `pipeline_main` defaults to `process_cplan.main`, resolved lazily via
    `_default_pipeline_main()` rather than at module scope: `process_cplan.py`
    requires `pandas`/`duckdb`, which are not installed in the lean, API-only
    environment this module also needs to import into (e.g. a `--skip-pipeline`-only
    sync run, or this module's own tests) — an eager import would make `daily_refresh`
    itself require those packages just to parse `--skip-pipeline`. If that import
    fails, it is caught here and turned into an actionable message — naming the
    missing dependency, the install command, and the `--skip-pipeline` alternative —
    instead of a bare traceback; the command then exits nonzero before the sync step
    runs, same as any other pipeline failure.

    `process_cplan.main()` reads its own flags (`--preview`, `--full-refresh`) straight
    off `sys.argv` and calls `sys.exit(1)` when no input CSVs are found. `sys.argv` is
    swapped to just the program name for the duration of the call so daily_refresh's
    own arguments (e.g. `--skip-pipeline`) can never be misread as a process_cplan
    flag; the resulting `SystemExit` is caught here instead of tearing down the whole
    command.
    """
    if pipeline_main is None:
        try:
            pipeline_main = _default_pipeline_main()
        except ImportError as exc:
            missing = exc.name or str(exc)
            print(f"Cannot run the snapshot pipeline: missing dependency '{missing}'.")
            print("Install the pipeline dependencies with: pip install pandas duckdb pyarrow")
            print("Or run with --skip-pipeline to sync the existing parquet snapshot only.")
            return False

    _banner("Step 1/5 - Snapshot pipeline (process_cplan)")
    original_argv = sys.argv
    sys.argv = original_argv[:1]
    try:
        pipeline_main()
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
        if code != 0:
            print(f"Snapshot pipeline failed (exit code {code}); skipping database sync.")
            return False
    finally:
        sys.argv = original_argv
    return True


def run_sync_step(settings_path: Path, parquet_path: Path) -> SyncReport:
    _banner("Step 2/5 - Database sync (sync_snapshot)")
    database_url = resolve_database_url(settings_path)
    report = sync_parquet(database_url, parquet_path)
    print(format_report(report))
    return report


def run_standalone_step(settings_path: Path) -> bool:
    """Export the read-only standalone studio. Never fatal.

    The refresh's job is done once the database is current; the standalone file
    is a convenience on top. A failure here — no write permission, a locked
    output file still open in a browser — must not make a successful refresh
    report failure, so it is caught, named, and the command still exits zero.
    The inverse asymmetry is deliberate: run on its own, the build fails loudly
    (see `build_studio_standalone.main`), because there the file *is* the point.
    """
    _banner("Step 3/5 - Standalone studio export (build_studio_standalone)")
    try:
        from pipeline.scripts.build_studio_standalone import build, default_out, older_copy

        database_url = resolve_database_url(settings_path)
        written = build(database_url, default_out())
    except Exception as exc:  # noqa: BLE001 - deliberately broad; see docstring
        print(f"Standalone export skipped: {type(exc).__name__}: {exc}")
        print("The database is up to date regardless; rerun with")
        print("  python -m pipeline.scripts.build_studio_standalone")
        return False
    print(f"Wrote {written} ({written.stat().st_size / 1024:,.0f} KB)")
    old = older_copy(written)
    if old is not None:
        print(f"  An older copy is still at {old} and is no longer refreshed -- "
              "move it to _to_delete.")
    return True


def run_coming_up_step(out_dir: Path | None = None) -> bool:
    """Write the leadership coming-up page from the CSV exports. Never fatal.

    It reads the exports, not the database, so it runs under `--skip-pipeline`
    too and a database problem cannot stop it. The same asymmetry as step 3:
    the refresh has done its job once the database is current, so a page that
    cannot be written -- an output file held by a sync client, a member list
    that does not parse, a missing library -- is named with the command to
    rerun it, and the refresh still exits zero. Run on its own,
    `report_coming_up` fails loudly instead, because there the page is the point.
    """
    _banner("Step 4/5 - Coming-up page (report_coming_up)")
    try:
        from pipeline.scripts import report_coming_up

        result = report_coming_up.build(out_dir=out_dir)
    except Exception as exc:  # noqa: BLE001 - deliberately broad; see docstring
        print(f"Coming-up page skipped: {type(exc).__name__}: {exc}")
        print("The database is up to date regardless; rerun with comingup.cmd, or")
        print("  python -m pipeline.scripts.report_coming_up")
        return False
    if result is None:
        # resolve_scope returns None for unreadable exports AND for a member
        # list it cannot use; the reason is in the lines above either way.
        print("Coming-up page skipped: it could not be built (see above).")
        print("Rerun with comingup.cmd, or")
        print("  python -m pipeline.scripts.report_coming_up")
        return False
    return True


def run_agent_pack_step(out_dir: Path | None = None) -> bool:
    """Rebuild the agent pack and mirror it into the agent's folder. Never fatal.

    Like step 4 it reads the exports, not the database. A pack that cannot be
    built -- a locked knowledge folder, a mirror folder that is not there -- is
    named with the command to rerun it, and the refresh still exits zero: the
    agent keeps yesterday's pack, which says its own date.
    """
    _banner("Step 5/5 - Agent pack (build_agent_pack)")
    try:
        from pipeline.scripts import build_agent_pack

        code = build_agent_pack.main(["--out-dir", str(out_dir)] if out_dir else [])
    except Exception as exc:  # noqa: BLE001 - deliberately broad; see docstring
        print(f"Agent pack skipped: {type(exc).__name__}: {exc}")
        print("The database and the page are up to date regardless; rerun with agentpack.cmd, or")
        print("  python -m pipeline.scripts.build_agent_pack")
        return False
    if code:
        print(f"Agent pack skipped: it exited with code {code} (see above).")
        print("Rerun with agentpack.cmd, or")
        print("  python -m pipeline.scripts.build_agent_pack")
        return False
    return True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--settings", type=Path, default=default_settings_path())
    parser.add_argument("--parquet", type=Path, default=DEFAULT_PARQUET)
    parser.add_argument(
        "--skip-pipeline",
        action="store_true",
        help="Skip the CSV pipeline step and sync the existing parquet snapshot only.",
    )
    parser.add_argument(
        "--skip-standalone",
        action="store_true",
        help="Skip the read-only standalone studio export.",
    )
    parser.add_argument(
        "--skip-coming-up",
        action="store_true",
        help="Skip writing the leadership coming-up page.",
    )
    parser.add_argument(
        "--skip-agent-pack",
        action="store_true",
        help="Skip rebuilding the agent pack (and its Week Ahead data).",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help=("Folder the coming-up page and the agent-builder files go under "
              "(default: CPLAN_OUT_DIR, else OneDrive's CPLAN Output, else "
              "pipeline/output). Must exist."),
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    # Checked before step 1 rather than inside steps 4 and 5, which survive any
    # failure: a mistyped folder there would be reported as two skipped steps
    # at the end of a run that otherwise looks clean.
    if args.out_dir is not None and not args.out_dir.is_dir():
        parser.error(f"--out-dir {args.out_dir} does not exist")

    if args.skip_pipeline:
        print("Skipping snapshot pipeline (--skip-pipeline); syncing the existing parquet snapshot only.")
    elif not run_pipeline_step():
        sys.exit(1)

    run_sync_step(args.settings, args.parquet)
    if not args.skip_standalone:
        run_standalone_step(args.settings)
    if not args.skip_coming_up:
        run_coming_up_step(args.out_dir)
    if not args.skip_agent_pack:
        run_agent_pack_step(args.out_dir)
    print()
    print("Daily refresh complete.")


if __name__ == "__main__":
    main()
