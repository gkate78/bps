"""How many copies of each bill's receipt print: business_profiles.receipt_copies (BPS-323).

2 for every existing shop, as before; changed in Admin Settings (1 to 3).

Revision ID: 0009_receipt_copies
Revises: 0008_local_time_everywhere
Create Date: 2026-12-13
"""
import sqlalchemy as sa
from alembic import op

revision = "0009_receipt_copies"
down_revision = "0008_local_time_everywhere"
branch_labels = None
depends_on = None


def _columns(table: str):
    """The table's column names, or None when there is no such table (e.g. a partial old database)."""
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return None
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    columns = _columns("business_profiles")
    if columns is not None and "receipt_copies" not in columns:
        with op.batch_alter_table("business_profiles") as batch:
            batch.add_column(sa.Column("receipt_copies", sa.Integer(), nullable=False, server_default="2"))


def downgrade() -> None:
    columns = _columns("business_profiles")
    if columns is not None and "receipt_copies" in columns:
        with op.batch_alter_table("business_profiles") as batch:
            batch.drop_column("receipt_copies")
