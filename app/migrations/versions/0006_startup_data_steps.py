"""Run once what the app used to do to the data on every start: keep one customer account per account number
(with a unique index), and uppercase and trim names, accounts, notes and references. From now on the app keeps them
so when rows are saved (app/uppercase.py), and nothing changes data at startup outside a migration (DEC-110).

Safe on any database: on one already clean it changes nothing.

Revision ID: 0006_startup_data_steps
Revises: 0005_biller_channel_fees
Create Date: 2026-12-11
"""
import sqlalchemy as sa
from alembic import op

revision = "0006_startup_data_steps"
down_revision = "0005_biller_channel_fees"
branch_labels = None
depends_on = None

# The same columns as app/uppercase.py, written out here so later code changes don't change this revision.
UPPERCASE = {
    "user_accounts": ["first_name", "last_name"],
    "business_profiles": ["business_name", "business_address", "business_phone", "business_email", "tin_number", "receipt_footer"],
    "bill_records": ["account", "biller", "customer_name", "cp_number", "notes", "reference"],
}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "customer_accounts" in tables:
        unique = any(ix.get("unique") and ix["column_names"] == ["account"] for ix in inspector.get_indexes("customer_accounts"))
        if not unique:
            # The newest row of each account is kept (as the startup step did).
            op.execute("DELETE FROM customer_accounts WHERE id NOT IN (SELECT MAX(id) FROM customer_accounts GROUP BY account)")
            op.execute("DROP INDEX IF EXISTS uq_customer_account_biller")
            op.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_customer_account ON customer_accounts(account)")
    for table, columns in UPPERCASE.items():
        if table not in tables:
            continue
        present = {c["name"] for c in inspector.get_columns(table)}
        cols = [c for c in columns if c in present]
        if cols:
            sets = ", ".join(f"{c} = UPPER(TRIM({c}))" for c in cols)
            where = " OR ".join(f"{c} <> UPPER(TRIM({c}))" for c in cols)
            op.execute(f"UPDATE {table} SET {sets} WHERE {where}")  # NULLs stay NULL


def downgrade() -> None:
    pass  # nothing to undo: the original spelling isn't kept, and the unique index stays
