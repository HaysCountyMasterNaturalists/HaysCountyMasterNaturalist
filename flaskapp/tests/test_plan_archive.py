"""Tests for users.plan_archive, the pure set-algebra archive decision used by
the spreadsheet import."""
import openpyxl

from flask_app.users import find_archived_sheet, plan_archive, project_ids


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


class _Sheet:
    def __init__(self, rows):
        self.rows = rows

    def iter_rows(self, values_only=True):
        return iter(self.rows)


def test_archived_ids_normalized_like_active():
    ws = _Sheet([(420.0, 'River Rangers'), ('#', 'hdr'), (None,)])
    assert project_ids(ws) == {'420'}


def test_already_archived_not_reported_again():
    assert plan_archive(set(), {'420'}, {'420'}, {'420'})['archive'] == set()


def test_no_archived_sheet_is_noop():
    wb = openpyxl.Workbook()
    wb.active.title = 'ACTIVE Projects'
    wb.create_sheet('Open Sheet')
    assert find_archived_sheet(wb) is None
    arch = wb.create_sheet('Archived Projects')
    assert find_archived_sheet(wb) is arch
