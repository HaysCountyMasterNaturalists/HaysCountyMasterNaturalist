"""Tests for the SQL flow of users.import_workbook, using a scripted fake cursor."""
from datetime import datetime

from flask_app.users import import_workbook

TS = datetime(2026, 12, 2, 12, 0, 0)


class FakeCursor:
    def __init__(self, fetchones=(), fetchalls=()):
        self.calls = []
        self._one = list(fetchones)
        self._all = list(fetchalls)

    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        return 0

    def fetchone(self):
        return self._one.pop(0)

    def fetchall(self):
        return self._all.pop(0)

    def sql_index(self, marker):
        return next(i for i, (s, _) in enumerate(self.calls) if marker in s)


class Sheet:
    def __init__(self, rows, title='Sheet'):
        self.rows = rows
        self.title = title

    def iter_rows(self, values_only=True):
        return iter(self.rows)


def _cursor(registry, names=None):
    # fetchall order: users, registry SELECT, (archived name lookups use
    # fetchone), then the not-in-upload SELECT.
    return FakeCursor(
        fetchones=[(TS,)] + [(n,) for n in (names or [])],
        fetchalls=[[], registry, []],
    )


ACTIVE = Sheet([(1, 'Alpha', None, None, 'RM', '')], 'ACTIVE')


def test_registry_read_precedes_upsert_and_upsert_clears_archived_at():
    cur = _cursor([('1', 0)])
    import_workbook(cur, ACTIVE)
    read = cur.sql_index('archived_at IS NOT NULL FROM projects')
    upsert = cur.sql_index('INSERT INTO projects')
    assert read < upsert
    assert 'archived_at = NULL' in cur.calls[upsert][0]


def test_archived_sheet_stamps_with_coalesce_and_ids():
    cur = _cursor([('1', 0), ('420', 0)], names=['Old'])
    archived = Sheet([(420, 'Old')], 'Archived')
    result = import_workbook(cur, ACTIVE, archived)
    sql, params = cur.calls[cur.sql_index('UPDATE projects')]
    assert 'COALESCE(archived_at' in sql
    assert params['p0'] == '420' and params['ts'] == TS
    assert [p['project_id'] for p in result['archived']] == ['420']


def test_no_archived_sheet_issues_no_stamp_but_reports_unarchived():
    cur = _cursor([('1', 1)])
    result = import_workbook(cur, ACTIVE, None)
    assert not any('UPDATE projects' in s for s, _ in cur.calls)
    assert [p['project_id'] for p in result['unarchived']] == ['1']
