"""Business profiles get the shop's look: a brand colour and a logo image (Settings → Business & bills → Look).

Revision ID: 0010_shop_look
Revises: 0009_receipt_copies
Create Date: 2026-12-19
"""
import sqlalchemy as sa
from alembic import op

revision = "0010_shop_look"
down_revision = "0009_receipt_copies"
branch_labels = None
depends_on = None

COLUMNS = (
    ("brand_color", sa.String(length=7)),
    ("logo_data", sa.LargeBinary()),
    ("logo_mime", sa.String(length=40)),
)


def _columns(table: str):
    """The table's column names, or None when there is no such table (e.g. a partial old database)."""
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return None
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    columns = _columns("business_profiles")
    if columns is None:
        return
    missing = [(name, kind) for name, kind in COLUMNS if name not in columns]
    if missing:
        with op.batch_alter_table("business_profiles") as batch:
            for name, kind in missing:
                batch.add_column(sa.Column(name, kind, nullable=True))


def downgrade() -> None:
    columns = _columns("business_profiles")
    if columns is None:
        return
    present = [name for name, _ in COLUMNS if name in columns]
    if present:
        with op.batch_alter_table("business_profiles") as batch:
            for name in present:
                batch.drop_column(name)
