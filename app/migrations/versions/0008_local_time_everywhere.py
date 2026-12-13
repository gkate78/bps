"""One time rule (BPS-292, DEC-112): every timestamp is the shop's local time, without a zone.

Until now the bills side's bookkeeping columns were written in UTC (datetime.utcnow) while sales, payments,
End of day and bill times were local. This moves the UTC columns to the shop's zone (app/clock.py, Asia/Manila
by default; it has had no daylight saving since 1978, so it is 8 hours on every row):

- created_at and updated_at of user_accounts, customer_accounts, business_profiles, biller_rules,
  payment_channels; created_at of auth_event_logs, record_audit_logs, bill_record_import_raw;
- user_accounts.otp_expires_at and locked_until (compared with "now", so they move with it);
- bill_records.created_at, except rows already local: the demo data writes created_at = txn_datetime;
- bill_records.updated_at, which was written both ways: some saves used local time. A row counts as local when
  it matches one of the bill's audit rows (UTC) 8 hours later and matches none at the same moment, or when it's
  demo data (updated_at = created_at = txn_datetime). Every other row was written in UTC.

Values are written back in SQLAlchemy's format (YYYY-MM-DD HH:MM:SS.ffffff). Runs once, like every migration;
a backup is made before it (app/migrate.py). Downgrade does nothing: the mixed column can't be split again.

Revision ID: 0008_local_time_everywhere
Revises: 0007_schema_matches_models
Create Date: 2026-12-11
"""
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from alembic import op

from app.clock import SHOP_TIMEZONE

revision = "0008_local_time_everywhere"
down_revision = "0007_schema_matches_models"
branch_labels = None
depends_on = None

UTC_COLUMNS = {
    "user_accounts": ["created_at", "updated_at", "otp_expires_at", "locked_until"],
    "customer_accounts": ["created_at", "updated_at"],
    "business_profiles": ["created_at", "updated_at"],
    "biller_rules": ["created_at", "updated_at"],
    "payment_channels": ["created_at", "updated_at"],
    "auth_event_logs": ["created_at"],
    "record_audit_logs": ["created_at"],
    "bill_record_import_raw": ["created_at"],
}
SAME_MOMENT = timedelta(seconds=5)  # an audit row is written in the same save as the bill


def _parse(value):
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value))


def _local(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc).astimezone(SHOP_TIMEZONE).replace(tzinfo=None)


def _text(value: datetime) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S.%f")


def _columns(inspector, table):
    return {c["name"] for c in inspector.get_columns(table)}


def _bill_rows_to_move(bind, columns):
    """(id, new created_at or None, new updated_at or None) for each bill whose stamps were UTC."""
    audits = {}
    inspector = sa.inspect(bind)
    if "record_audit_logs" in set(inspector.get_table_names()) and "record_id" in _columns(inspector, "record_audit_logs"):
        for record_id, at in bind.execute(sa.text("SELECT record_id, created_at FROM record_audit_logs "
                                                  "WHERE record_id IS NOT NULL")):
            audits.setdefault(record_id, []).append(_parse(at))

    def near(at, stamps):
        return any(abs(at - s) <= SAME_MOMENT for s in stamps)

    moves = []
    if not {"created_at", "updated_at"} <= columns:
        return moves
    txn = "txn_datetime" if "txn_datetime" in columns else "NULL"
    rows = bind.execute(sa.text(f"SELECT id, {txn}, created_at, updated_at FROM bill_records")).all()
    for bill_id, txn_at, created, updated in rows:
        txn_at, created, updated = _parse(txn_at), _parse(created), _parse(updated)
        demo = created is not None and created == txn_at
        new_created = None if demo or created is None else _local(created)
        new_updated = None
        if updated is not None and not (demo and updated == created):
            stamps = audits.get(bill_id, [])
            # Written in local time: an audit row (UTC) sits 8 hours before it and none at the same moment.
            utc_if_local = updated - (_local(updated) - updated)
            written_local = near(utc_if_local, stamps) and not near(updated, stamps)
            if not written_local:
                new_updated = _local(updated)
        if new_created or new_updated:
            moves.append((bill_id, new_created, new_updated))
    return moves


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    # Bills first: their updated_at is matched against the audit rows while those are still in UTC.
    if "bill_records" in tables:
        for bill_id, created, updated in _bill_rows_to_move(bind, _columns(inspector, "bill_records")):
            sets = {}
            if created:
                sets["created_at"] = _text(created)
            if updated:
                sets["updated_at"] = _text(updated)
            assignments = ", ".join(f"{name} = :{name}" for name in sets)
            bind.execute(sa.text(f"UPDATE bill_records SET {assignments} WHERE id = :id"), {**sets, "id": bill_id})

    for table, wanted in UTC_COLUMNS.items():
        if table not in tables:
            continue
        present = [c for c in wanted if c in _columns(inspector, table)]
        for column in present:
            rows = bind.execute(sa.text(f"SELECT id, {column} FROM {table} WHERE {column} IS NOT NULL")).all()
            for row_id, value in rows:
                bind.execute(sa.text(f"UPDATE {table} SET {column} = :v WHERE id = :id"),
                             {"v": _text(_local(_parse(value))), "id": row_id})


def downgrade() -> None:
    pass
