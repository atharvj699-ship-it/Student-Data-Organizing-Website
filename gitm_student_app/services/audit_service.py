"""Append-only audit trail for sensitive administrative actions."""
import json

from db import utcnow_iso


def log_action(db, admin_id, action, entity_type=None, entity_id=None, details=None, ip=None):
    """Insert one audit row. Call inside the same transaction as the change being audited.

    ``details`` must be a small dict WITHOUT personal data (no names, phones, addresses).
    """
    db.execute(
        "INSERT INTO audit_logs (admin_id, action, entity_type, entity_id, details, ip_address, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            admin_id,
            action,
            entity_type,
            entity_id,
            json.dumps(details, sort_keys=True) if details else None,
            ip,
            utcnow_iso(),
        ),
    )


def recent_logs(db, limit=50):
    return db.execute(
        "SELECT a.id, a.action, a.entity_type, a.entity_id, a.details, a.created_at, "
        "       adm.username AS admin_username "
        "FROM audit_logs a LEFT JOIN administrators adm ON adm.id = a.admin_id "
        "ORDER BY a.id DESC LIMIT ?",
        (limit,),
    ).fetchall()
