"""The synced library folders CPLAN delivers into, found by their shape.

Two folders sit in a synced document library -- beside OneDrive rather than
inside it -- under a tenant and a site that differ per machine and per person,
so no path to them can be written down here:

    <profile>\\<tenant>\\<site> - <library>\\CPLAN\\agent       the agent's knowledge
    <profile>\\<tenant>\\<site> - <library>\\CPLAN\\dashboard   the pages people open

Their *shape* can be written down: two named segments at the end of a path,
created by hand by whoever wants the library fed. Creating the folder is the
whole instruction.

Kept free of pandas and duckdb, because the standalone studio export resolves
its folder here and runs in environments that have neither.
"""

import os
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[2]

DASHBOARD_DIR_ENV = "CPLAN_DASHBOARD_DIR"
DASHBOARD_DIR_TAIL = Path("CPLAN") / "dashboard"


class DashboardDirError(Exception):
    """The dashboard folder was named and is missing, or is not unique."""


def find_synced_dirs(tail, exclude=None):
    """Every `<tail>` folder one or two levels under the user profile, sorted.

    One and two deep is where both layouts put it: a synced library lands at
    `<profile>\\<tenant>\\<site> - <library>\\`, and OneDrive one level
    shallower. Nothing is created, and nothing inside `exclude` (the checkout)
    counts: a repository that grows such a folder must not become a target.
    """
    exclude = REPO_DIR if exclude is None else exclude
    found = []
    for depth in ("*", "*/*"):
        for path in Path.home().glob(f"{depth}/{Path(tail).as_posix()}"):
            if path.is_dir() and exclude not in path.parents and path not in found:
                found.append(path)
    return sorted(found)


def resolve_dashboard_dir(explicit=None):
    """The dashboard folder, or None when there is none to find.

    Named first -- `explicit`, then `CPLAN_DASHBOARD_DIR` -- and a named
    folder must exist. Unnamed, exactly one `CPLAN\\dashboard` under the
    profile is used. Two are an error rather than a guess: a page in the
    wrong library is not visible from the right one.
    """
    named = explicit or os.environ.get(DASHBOARD_DIR_ENV, "").strip() or None
    if named:
        folder = Path(named).expanduser()
        if not folder.is_dir():
            raise DashboardDirError(
                f"The dashboard folder {folder} does not exist. Create it, or name "
                f"another one ({DASHBOARD_DIR_ENV}).")
        return folder
    found = find_synced_dirs(DASHBOARD_DIR_TAIL)
    if len(found) > 1:
        listed = "; ".join(str(path) for path in found)
        raise DashboardDirError(
            f"{len(found)} dashboard folders found, so none was written to: {listed}. "
            f"Name the one you mean with {DASHBOARD_DIR_ENV}.")
    return found[0] if found else None
