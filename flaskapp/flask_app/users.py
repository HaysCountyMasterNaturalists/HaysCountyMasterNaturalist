import io
import json
import re

import openpyxl
from flask import Blueprint, request

from flask_app.auth import admin_required
from flask_app.db import get_db
from flask_app.opportunities import convert_to_readable_local


bp = Blueprint('users', __name__)

EMAIL_RE = re.compile(r'[\w.\-+]+@[\w.\-]+\.\w+')

# The category codes the app recognizes (see utils.js CATEGORY_CODES).
KNOWN_CATEGORIES = {'PO', 'DO', 'TG', 'RM', 'NPA', 'CB', 'FR', 'AT', 'EV'}


def clean_categories(raw, skipped=None):
    '''Parse a spreadsheet "Categories" cell into a deduped, ordered list of
    valid category codes. Tolerates messy delimiters (commas, periods,
    semicolons, slashes, newlines, e.g. the "PO. DO" typo) and drops anything
    not in KNOWN_CATEGORIES, recording drops in ``skipped``.'''
    out = []
    for token in re.split(r'[,\n.;/]+', raw):
        code = token.strip().upper()
        if not code:
            continue
        if code in KNOWN_CATEGORIES:
            if code not in out:
                out.append(code)
        elif skipped is not None:
            skipped.add(code)
    return out


def plan_archive(active_ids, archived_ids, existing_ids, currently_archived):
    '''Decide archive changes from one import. ``active_ids`` and
    ``archived_ids`` are the two spreadsheet tabs; ``existing_ids`` is the
    project registry. Returns sets under:

    - ``archive``: newly archived (in the archived tab, not active, not already archived)
    - ``stamp``: every archived-tab id in the registry and not active, so the
      import can refresh its timestamp
    - ``unarchive``: active ids that are currently archived
    - ``conflicts``: ids listed on both tabs (active wins; they are not archived)
    '''
    stamp = (archived_ids & existing_ids) - active_ids
    return {
        'archive': stamp - currently_archived,
        'stamp': stamp,
        'unarchive': active_ids & currently_archived,
        'conflicts': active_ids & archived_ids,
    }


@bp.route('/api/users')
@admin_required
def list():
    users = []
    with get_db() as cursor:
        cursor.execute(
            """SELECT id, email, admin, project_coordinator, last_login
                FROM master_naturalist ORDER BY email"""
        )
        db_users = cursor.fetchall()

        # The (project, category) combos each coordinator is assigned to --
        # the same granularity as the Manage Projects page.
        cursor.execute(
            """SELECT ca.coordinator_id, ca.project_id, ca.category, p.name
                FROM coordinator_assignments ca
                LEFT JOIN projects p ON p.project_id = ca.project_id
                ORDER BY ca.project_id, ca.category"""
        )
        assigned = {}
        for coordinator_id, project_id, category, name in cursor.fetchall():
            assigned.setdefault(coordinator_id, []).append(
                {'project_id': project_id, 'category': category, 'name': name}
            )

    users = [
        {
            'id': user[0],
            'email': user[1],
            'admin': user[2],
            'project_coordinator': user[3],
            'last_login': convert_to_readable_local(user[4]),
            'assigned_projects': assigned.get(user[0], []),
        }
        for user in db_users
    ]

    return users

@bp.route('/api/users/<int:id>', methods=['POST'])
@admin_required
def update(id):
    data = request.get_json()
    try:
        with get_db() as cursor:
            cursor.execute(
                """UPDATE master_naturalist
                    SET
                        admin = %(admin)s,
                        project_coordinator = %(project_coordinator)s
                    WHERE id = %(id)s""",
                {
                    'id': id,
                    'admin': 1 if data.get('admin') else 0,
                    'project_coordinator': 1 if data.get('project_coordinator') else 0,
                }
            )
    except Exception as e:
        return { 'error': str(e) }, 400

    return { 'success': True }


@bp.route('/api/history')
@admin_required
def history():
    '''Opportunity audit log, newest first. Optional filters: ``user`` (the
    editor who made the change) and ``project`` (the project_id recorded in the
    snapshot at the time of the change). For updates, the field-level diff is
    read from the ``changes`` stored on the row when the edit happened.'''
    user_filter = request.args.get('user')
    project_filter = request.args.get('project')
    clauses, params = [], {}
    if user_filter:
        clauses.append("h.changed_by = %(user)s")
        params['user'] = user_filter
    if project_filter:
        clauses.append("JSON_UNQUOTE(JSON_EXTRACT(h.snapshot, '$.project_id')) = %(project)s")
        params['project'] = project_filter
    where = ('WHERE ' + ' AND '.join(clauses)) if clauses else ''

    with get_db() as cursor:
        cursor.execute("SELECT project_id, name FROM projects")
        project_names = {pid: name for pid, name in cursor.fetchall()}

        cursor.execute(
            f"""SELECT h.id, h.opportunity_id, h.action, h.changed_by,
                       h.changed_at, h.snapshot, h.changes, m.email
                FROM opportunity_history h
                LEFT JOIN master_naturalist m ON m.id = h.changed_by
                {where}
                ORDER BY h.changed_at DESC, h.id DESC
                LIMIT 500""",
            params
        )
        rows = cursor.fetchall()

    out = []
    for hid, opp_id, action, changed_by, changed_at, snapshot, changes, email in rows:
        snapshot = json.loads(snapshot) if isinstance(snapshot, str) else (snapshot or {})
        snapshot = snapshot or {}
        changes = json.loads(changes) if isinstance(changes, str) else changes
        project_id = snapshot.get('project_id')
        out.append({
            'id': hid,
            'opportunity_id': opp_id,
            'action': action,
            'changed_by': changed_by,
            'changed_at': convert_to_readable_local(changed_at),
            'email': email,
            'title': snapshot.get('title'),
            'project_id': project_id,
            'project_name': project_names.get(project_id),
            'category': snapshot.get('category'),
            'changes': changes or [],
        })
    return out


@bp.route('/api/assignments')
@admin_required
def list_assignments():
    '''All (project, category) <-> coordinator assignments, with email.'''
    with get_db() as cursor:
        cursor.execute(
            """SELECT ca.id, ca.project_id, ca.category, ca.coordinator_id, m.email
                FROM coordinator_assignments ca
                JOIN master_naturalist m ON m.id = ca.coordinator_id
                ORDER BY ca.project_id, ca.category, m.email"""
        )
        rows = cursor.fetchall()
    return [
        {'id': r[0], 'project_id': r[1], 'category': r[2],
         'coordinator_id': r[3], 'email': r[4]}
        for r in rows
    ]


@bp.route('/api/assignments', methods=['POST'])
@admin_required
def create_assignment():
    data = request.get_json()
    project_id = (data.get('project_id') or '').strip()
    category = (data.get('category') or '').strip()
    coordinator_id = data.get('coordinator_id')
    if not project_id or not category or not coordinator_id:
        return { 'error': 'project_id, category and coordinator_id are required' }, 400
    try:
        with get_db() as cursor:
            cursor.execute(
                """INSERT INTO coordinator_assignments (project_id, category, coordinator_id)
                    VALUES (%(project_id)s, %(category)s, %(coordinator_id)s)""",
                {'project_id': project_id, 'category': category, 'coordinator_id': coordinator_id}
            )
    except Exception as e:
        return { 'error': str(e) }, 400

    return { 'success': True }


@bp.route('/api/assignments/delete/<int:id>', methods=['POST'])
@admin_required
def delete_assignment(id):
    try:
        with get_db() as cursor:
            cursor.execute(
                "DELETE FROM coordinator_assignments WHERE id = %(id)s",
                {'id': id}
            )
    except Exception as e:
        return { 'error': str(e) }, 400

    return { 'success': True }


@bp.route('/api/projects/import', methods=['POST'])
@admin_required
def import_projects():
    '''Populate the project registry + coordinator assignments from an uploaded
    "Current Projects" spreadsheet. Upserts projects, and for each coordinator
    email that matches an existing user, creates an assignment. Reports emails
    that didn't match (no users are created). Nothing is persisted to the repo.'''
    upload = request.files.get('file')
    if upload is None:
        return { 'error': 'No file uploaded' }, 400
    try:
        wb = openpyxl.load_workbook(io.BytesIO(upload.read()), data_only=True)
    except Exception as e:
        return { 'error': f'Could not read spreadsheet: {e}' }, 400

    # Prefer the "ACTIVE Projects" sheet; fall back to the first sheet.
    ws = next(
        (s for s in wb.worksheets
         if 'active' in s.title.lower() and 'project' in s.title.lower()),
        wb.worksheets[0]
    )

    try:
        with get_db() as cursor:
            summary = import_workbook(cursor, ws, find_archived_sheet(wb))
    except Exception as e:
        return { 'error': str(e) }, 400

    return { 'success': True, **summary }


def find_archived_sheet(wb):
    '''The workbook's "Archived Projects" sheet (first title containing
    "archiv"), or None.'''
    return next((s for s in wb.worksheets if 'archiv' in s.title.lower()), None)


def _project_id(cell):
    '''A project row's id (col A as a string), or None if the cell isn't a number.'''
    return str(int(cell)) if isinstance(cell, (int, float)) else None


def project_ids(ws):
    '''Project ids on ``ws``: rows whose first cell is a number, as strings.'''
    return {pid for pid in (_project_id(row[0]) for row in ws.iter_rows(values_only=True))
            if pid is not None}


def import_workbook(cursor, ws, archived_ws=None):
    '''Upsert projects and create coordinator assignments from worksheet ``ws``.

    Project rows are those whose first cell is a number (col A=#, B=Name,
    E=Categories, F=Project Coordinator). Projects already in the registry that
    are listed on ``archived_ws`` are stamped archived; projects on ``ws`` are
    unarchived. Returns a summary dict.'''
    cursor.execute("SELECT LOWER(email), id FROM master_naturalist")
    users = {email: uid for email, uid in cursor.fetchall()}

    # One timestamp for the whole upload: projects stamped with it are "in this
    # upload"; any project with an older/NULL last_imported is stale.
    cursor.execute("SELECT UTC_TIMESTAMP()")
    batch_ts = cursor.fetchone()[0]

    # Read before the upsert loop, which clears archived_at.
    cursor.execute("SELECT project_id, archived_at IS NOT NULL FROM projects")
    existing_rows = cursor.fetchall()
    existing_ids = {r[0] for r in existing_rows}
    currently_archived = {r[0] for r in existing_rows if r[1]}

    projects_upserted = 0
    active_names = {}
    assignments_created = 0
    unmatched = set()
    skipped_categories = set()
    for row in ws.iter_rows(values_only=True):
        project_id = _project_id(row[0])
        if project_id is None:
            continue
        name = re.sub(r'\s+', ' ', str(row[1] or '')).strip()[:255]
        active_names[project_id] = name
        categories = clean_categories(str(row[4] or ''), skipped_categories) if len(row) > 4 else []
        cursor.execute(
            """INSERT INTO projects (project_id, name, categories, last_imported)
                VALUES (%(pid)s, %(name)s, %(cat)s, %(ts)s)
                ON DUPLICATE KEY UPDATE
                    name = VALUES(name), categories = VALUES(categories),
                    last_imported = VALUES(last_imported), archived_at = NULL""",
            {'pid': project_id, 'name': name, 'cat': ','.join(categories), 'ts': batch_ts}
        )
        projects_upserted += 1

        # The project's coordinator(s) get assigned to each of its categories.
        coord_cell = str(row[5] or '') if len(row) > 5 else ''
        for email in EMAIL_RE.findall(coord_cell):
            email = email.lower()
            uid = users.get(email)
            if not uid:
                unmatched.add(email)
                continue
            for category in categories:
                assignments_created += cursor.execute(
                    """INSERT IGNORE INTO coordinator_assignments
                            (project_id, category, coordinator_id)
                        VALUES (%(pid)s, %(cat)s, %(uid)s)""",
                    {'pid': project_id, 'cat': category, 'uid': uid}
                )

    plan = plan_archive(set(active_names),
                        project_ids(archived_ws) if archived_ws is not None else set(),
                        existing_ids, currently_archived)
    if plan['stamp']:
        params = {f'p{i}': pid for i, pid in enumerate(sorted(plan['stamp']))}
        in_list = ', '.join(f'%({k})s' for k in params)
        cursor.execute(
            f"""UPDATE projects
                SET archived_at = COALESCE(archived_at, %(ts)s), last_imported = %(ts)s
                WHERE project_id IN ({in_list})""",
            {**params, 'ts': batch_ts}
        )

    registry_names = {}
    for pid in plan['archive']:
        cursor.execute("SELECT name FROM projects WHERE project_id = %(pid)s", {'pid': pid})
        registry_names[pid] = cursor.fetchone()[0]

    def listed(ids):
        return [{'project_id': pid, 'name': active_names.get(pid, registry_names.get(pid))}
                for pid in sorted(ids)]

    # Projects in the registry that this upload did NOT include (stale).
    cursor.execute(
        """SELECT project_id, name FROM projects
            WHERE last_imported IS NULL OR last_imported < %(ts)s
            ORDER BY project_id""",
        {'ts': batch_ts}
    )
    not_in_upload = [{'project_id': r[0], 'name': r[1]} for r in cursor.fetchall()]

    return {
        'projects_upserted': projects_upserted,
        'assignments_created': assignments_created,
        'unmatched_emails': sorted(unmatched),
        'skipped_categories': sorted(skipped_categories),
        'not_in_upload': not_in_upload,
        'archived': listed(plan['archive']),
        'unarchived': listed(plan['unarchive']),
        'conflicts': listed(plan['conflicts']),
    }