"""Drop bill_records.amt2_cents: an old copy of late_charge_cents, written alongside it and read by nothing.

Revision ID: 0004_drop_amt2
Revises: 0003_register_rights
Create Date: 2026-12-03
"""
import sqlalchemy as sa
from alembic import op

revision = "0004_drop_amt2"
down_revision = "0003_register_rights"
branch_labels = None
depends_on = None


def _columns(table: str):
    """The table's column names, or None when there is no such table (e.g. a partial old database)."""
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return None
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    columns = _columns("bill_records")
    if columns is None or "amt2_cents" not in columns:
        return
    # Nothing is lost: a late charge kept only in the old column is copied over first.
    op.execute(
        "UPDATE bill_records SET late_charge_cents = amt2_cents "
        "WHERE COALESCE(late_charge_cents, 0) = 0 AND COALESCE(amt2_cents, 0) <> 0"
    )
    with op.batch_alter_table("bill_records") as batch:
        batch.drop_column("amt2_cents")


def downgrade() -> None:
    columns = _columns("bill_records")
    if columns is not None and "amt2_cents" not in columns:
        with op.batch_alter_table("bill_records") as batch:
            batch.add_column(sa.Column("amt2_cents", sa.Integer(), nullable=False, server_default="0"))
        op.execute("UPDATE bill_records SET amt2_cents = late_charge_cents")
