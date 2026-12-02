"""Tests for users.plan_archive, the pure set-algebra archive decision used by
the spreadsheet import."""
from flask_app.users import plan_archive


def test_archives_existing_project():
    r = plan_archive({'1'}, {'420'}, {'1', '420'}, set())
    assert r['archive'] == {'420'} and r['stamp'] == {'420'}


def test_ignores_archived_ids_not_in_registry():
    r = plan_archive(set(), {'999'}, {'420'}, set())
    assert r['archive'] == set() and r['stamp'] == set()


def test_already_archived_is_stamped_not_rearchived():
    r = plan_archive(set(), {'420'}, {'420'}, {'420'})
    assert r['archive'] == set() and r['stamp'] == {'420'}


def test_back_on_active_unarchives():
    r = plan_archive({'420'}, set(), {'420'}, {'420'})
    assert r['unarchive'] == {'420'}


def test_both_tabs_active_wins_and_conflicts():
    r = plan_archive({'420'}, {'420'}, {'420'}, set())
    assert r['archive'] == set() and r['stamp'] == set() and r['conflicts'] == {'420'}
