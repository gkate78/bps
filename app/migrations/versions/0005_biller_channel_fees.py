"""Per-biller fees for the other payment channels: biller_rules.channel_fees_json.

A JSON object of channel code → fee in whole centavos (e.g. {"GCREDIT": 1000} for ₱10.00). A channel left out
costs its own fee from Settings, as before.

Revision ID: 0005_biller_channel_fees
Revises: 0004_drop_amt2
Create Date: 2026-12-09
"""
import sqlalchemy as sa
from alembic import op

revision = "0005_biller_channel_fees"
down_revision = "0004_drop_amt2"
branch_labels = None
depends_on = None


def _columns(table: str):
    """The table's column names, or None when there is no such table (e.g. a partial old database)."""
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return None
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    columns = _columns("biller_rules")
    if columns is not None and "channel_fees_json" not in columns:
        with op.batch_alter_table("biller_rules") as batch:
            batch.add_column(sa.Column("channel_fees_json", sa.Text(), nullable=False, server_default="{}"))


def downgrade() -> None:
    columns = _columns("biller_rules")
    if columns is not None and "channel_fees_json" in columns:
        with op.batch_alter_table("biller_rules") as batch:
            batch.drop_column("channel_fees_json")
