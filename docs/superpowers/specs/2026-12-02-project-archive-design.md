# Project archive state — design

Date: 2026-12-02 · Branch: `steve/change-logging` · Size: small change

## Intent

Coordinators should not be able to create activities against projects that have
ended. The "Current Projects" spreadsheet already tracks this by moving projects
to its **Archived Projects** tab, but the app ignores that tab.

The direction is to retire the spreadsheet and manage projects in the web UI.
So the archive state is a real field on `projects` that the spreadsheet import
sets **today**, and that a future project editor will set directly, with no
schema change needed at that point.

## Goals

- A per-project archive state stored in the DB.
- The spreadsheet import sets and clears it from the Archived / ACTIVE tabs.
- Archived projects are hidden from the activity form's project picker for new
  activities, and the backend refuses to create activities on them.
- Existing activities on an archived project keep working (view, edit, save).

## Non-goals

- No web UI for editing projects or toggling archive now.
- No bulk ingest of historical archived projects: Archived-tab rows whose
  project isn't already in the registry are ignored.
- Coordinator assignments are untouched by archiving.

## Anti-goals

- Archiving must never make an existing activity uneditable or fail to save.
- Must not hide anything based on the `stale` marker (it stays a warning only).

## Approaches considered

- **A. `archived BOOLEAN`.** Simplest; matches the `admin` / `project_coordinator`
  flag style. Loses *when* a project was archived.
- **B. `archived_at DATETIME NULL` (NULL = active). Chosen by Steve.** Same
  mechanics as A and records when the project was archived, which matters once
  the spreadsheet (the only current history) is retired. Costs one rule:
  re-imports must not reset an existing date.
- **C. Reuse `stale`.** Rejected: "missing from last upload" ≠ archived, and a
  future editor would have nothing to set.

## Design

### Schema

`migrate.py`: `ensure_column(cursor, 'projects', 'archived_at', 'archived_at DATETIME NULL AFTER last_imported')`.
Also add the column to the `CREATE TABLE projects` in `db.init_db()`.
Idempotent like the existing migrations.

### Import (`import_workbook` / `import_projects` in `users.py`)

`import_workbook` additionally takes the Archived worksheet (located by a title
containing `archived`; absent → archive step skipped). Using the one `batch_ts`:

- **ACTIVE rows** — existing upsert, plus `archived_at = NULL` (unarchive).
- **Archived rows** — for project_ids **already in `projects`** and **not on the
  ACTIVE tab**: `archived_at = COALESCE(archived_at, batch_ts)` (keeps the
  original date) and `last_imported = batch_ts`. Name/categories are not
  rewritten from the Archived tab. Unknown project_ids are ignored. No
  coordinator assignments are created from the Archived tab.
- **On both tabs** — ACTIVE wins (stays/becomes active); reported as a conflict.
- Summary gains `archived` (newly archived this run), `unarchived`, and
  `conflicts` — lists of `{project_id, name}`. Shown on Manage Projects next
  to the existing import summary.

The Archived tab's project-number column uses the same layout rule as ACTIVE
(col A is the number; non-numeric rows skipped).

### Stale marker

Unchanged formula (`last_imported` older than the newest import). Because
archived rows now get stamped too, "stale" narrows to "on **neither** tab" —
i.e. deleted from the spreadsheet. Stays a warning badge only. Both `stale` and
`last_imported` can be removed when the spreadsheet is retired.

### API

`GET /api/projects` returns `archived_at` (ISO string or null) and `archived`
(bool) per project.

### Backend validation (`opportunities.py`)

- **Create** — refuse when the target project is archived
  (`"This project is archived"`, 400). EXEMPT categories (AT/EV) unaffected.
- **Update** — refuse only when the edit **moves** the activity onto an archived
  project/category combo that differs from its current one. Saving an activity
  that already sits on an archived project is allowed.
- Implemented as a small `project_archived(cursor, project_id)` helper next to
  `combo_exists`; `combo_exists` itself is unchanged.

### Frontend

- `buildComboItems(projects, user, currentValue)` (`permissions.js`) skips
  archived projects, except the combo equal to `currentValue` (the activity
  being edited), so the existing selection stays valid.
- `OpportunityForm.vue` passes the current `category|project_id` when editing.
- `ProjectAssignments.vue`: grey "Archived" badge on archived combos (instead of
  the red stale badge); import summary lists archived/unarchived/conflicts.

### Tests

- Python unit tests (new `tests/test_import_workbook.py`, fake cursor or local
  DB per existing test style): archive existing; ignore unknown; keep original
  `archived_at` on re-import; unarchive when back on ACTIVE; both-tabs conflict;
  missing Archived sheet is a no-op; archived rows not stale.
- Python tests for create/update archive rules (create refused; update in place
  allowed; move onto archived refused).
- `permissions.spec.js`: archived hidden; current value kept when archived.

### Verification (requested)

1. Fresh DB from the PA snapshot: `BASELINE=~/hcmn-dev-seed/pa-20261130.sql.gz bash ~/hcmn-dev-seed/reseed-local.sh`
   (loads snapshot → runs migrations incl. `archived_at` → ingests
   `current-projects.xlsx`).
2. Check: `archived_at` column exists; #420 River Rangers is archived (on the
   Archived tab in the 2026-12-01 sheet, already in the registry); no
   Archived-only projects were inserted; summary counts match.
3. Re-run the import: `archived_at` dates unchanged; nothing newly archived.
4. In the running app: #420 absent from the new-activity picker; an existing
   #420 activity (if any) still opens and saves.

## Left to the builder

- Exact wording/styling of badges and summary text.
- Whether the import's summary lists are shown collapsed or inline.

Note: `reseed-local.sh` step 4 calls `import_workbook(cur, ws)` with only the
ACTIVE sheet; update it to pass the Archived sheet too, so verification step 1
exercises the archive path.
