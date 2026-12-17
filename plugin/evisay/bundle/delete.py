"""Delete a project: a backup first (secrets redacted, so it never fails on one), then every row of the project in one
transaction, children first, as restore replaces a project. Other projects' row counts are checked to be unchanged,
or nothing is deleted. Evidence bytes no remaining evidence row uses go too. A user decision (main session only)."""
from __future__ import annotations

import time
from pathlib import Path

from evisay.bundle.backup import _BLOB_TABLES, _q, _where, backup
from evisay.bundle.restore import _project_counts
from evisay.errors import Invalid
from evisay.storage import registry


def delete_project(svc, key: str, confirm: str | None, backup_dir: Path | None) -> dict:
    if confirm != key:
        raise Invalid(f"deleting a project cannot be undone: type the project key again to confirm (--confirm {key})")
    project = svc.get_project(key)
    saved = None
    if backup_dir is not None:
        backup_dir = Path(backup_dir)
        out = backup_dir / f"deleted-{key}-{time.strftime('%Y%m%d-%H%M%S')}.evisay"
        backup(svc, out, [key], False, allow_missing_evidence=True, redact_secrets=True)
        saved = str(out)
    tables = [n for n in registry.restore_order() if n not in _BLOB_TABLES and n != "users"]
    with svc.db.connect() as conn:
        row = conn.execute("select id, archived_at from projects where key = %s for update", (key,)).fetchone()
        if row is None or str(row["id"]) != str(project.id):
            raise Invalid(f"project {key} changed while it was being deleted; nothing was deleted")
        pid = row["id"]
        if row["archived_at"] is not None:  # an archived project refuses every write, deletes included
            conn.execute("update projects set archived_at = null, archived_by = null, archive_note = null "
                         "where id = %s", (pid,))
        others = [r["id"] for r in conn.execute("select id from projects where id <> %s", (pid,)).fetchall()]
        before = _project_counts(conn, others, tables)
        rows = _project_counts(conn, [pid], tables)
        for name in reversed(tables):
            conn.execute(f"delete from {_q(name)} t where {_where(conn, name)}", {"pids": [pid]})
        if _project_counts(conn, others, tables) != before:
            raise Invalid(f"deleting {key} would also remove rows of another project; nothing was deleted")
        # bytes no evidence row uses any more (their chunks go with them)
        blobs = conn.execute("delete from evidence_blobs b where not exists "
                             "(select 1 from evidence e where e.sha256 = b.sha256)").rowcount
    _forget_locally(key)
    return {"deleted": key, "backup": saved, "rows": {t: n for t, n in rows.items() if n},
            "evidence_blobs_removed": blobs}


def _forget_locally(key: str) -> None:
    """This machine's notes about the project: the active project, and the hooks' cached tracker entry."""
    from evisay import config

    try:
        if config.load().get("active_project") == key:
            config.set_value("active_project", None)
    except Exception:  # noqa: BLE001  (the project is gone either way)
        pass
    try:
        from evisay.trackers import active

        active.forget(key)
    except Exception:  # noqa: BLE001
        pass
