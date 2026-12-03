"""synced_folders.py: the dashboard folder is found like the agent folder."""

from pathlib import Path

import pytest

from pipeline.scripts import synced_folders
from pipeline.scripts.synced_folders import DashboardDirError, resolve_dashboard_dir

REAL_TAIL = Path("CPLAN") / "dashboard"


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(synced_folders.Path, "home", staticmethod(lambda: home))
    monkeypatch.setattr(synced_folders, "DASHBOARD_DIR_TAIL", REAL_TAIL)
    return home


def test_one_dashboard_folder_in_a_synced_library_is_found(home):
    folder = home / "Tenant" / "Site - Documents" / REAL_TAIL
    folder.mkdir(parents=True)
    assert resolve_dashboard_dir() == folder


def test_no_dashboard_folder_is_none_and_nothing_is_created(home):
    assert resolve_dashboard_dir() is None
    assert list(home.iterdir()) == []


def test_two_dashboard_folders_are_an_error_naming_both(home):
    first = home / "A - Documents" / REAL_TAIL
    second = home / "Tenant" / "B - Documents" / REAL_TAIL
    first.mkdir(parents=True), second.mkdir(parents=True)
    with pytest.raises(DashboardDirError) as exc:
        resolve_dashboard_dir()
    assert str(first) in str(exc.value) and str(second) in str(exc.value)


def test_a_named_folder_wins_and_must_exist(home, tmp_path, monkeypatch):
    (home / "Site - Documents" / REAL_TAIL).mkdir(parents=True)
    named = tmp_path / "elsewhere"
    named.mkdir()
    assert resolve_dashboard_dir(str(named)) == named
    monkeypatch.setenv(synced_folders.DASHBOARD_DIR_ENV, str(named))
    assert resolve_dashboard_dir() == named
    with pytest.raises(DashboardDirError):
        resolve_dashboard_dir(str(tmp_path / "typo"))


def test_a_folder_inside_the_checkout_never_counts(home, monkeypatch):
    checkout = home / "Projects"
    (checkout / REAL_TAIL).mkdir(parents=True)
    monkeypatch.setattr(synced_folders, "REPO_DIR", checkout)
    assert resolve_dashboard_dir() is None


def test_the_page_and_the_studio_land_in_the_dashboard_folder(tmp_path, monkeypatch):
    from pipeline.scripts import build_studio_standalone, report_coming_up

    dashboard = tmp_path / "dashboard"
    dashboard.mkdir()
    monkeypatch.setenv(synced_folders.DASHBOARD_DIR_ENV, str(dashboard))
    assert report_coming_up.resolve_page_dir() == dashboard
    # --out-dir moves the deliveries, not the folder people already look in.
    assert report_coming_up.resolve_page_dir(str(tmp_path)) == dashboard
    assert build_studio_standalone.default_out() == dashboard / "cplan_studio_standalone.html"


def test_without_a_dashboard_folder_the_studio_stays_in_the_checkout():
    from pipeline.scripts import build_studio_standalone

    assert build_studio_standalone.default_out() == build_studio_standalone.DEFAULT_OUT
