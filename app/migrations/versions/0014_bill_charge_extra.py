"""An extra service charge on every bill from a set date (BPS-343): business_profiles.bill_charge_extra_cents and
bill_charge_extra_from.

None for every existing shop (0 and no date). A new database already has the columns from the models, so each is
added only when missing.

Revision ID: 0014_bill_charge_extra
Revises: 0013_taxes
Create Date: 2026-12-30
"""
import sqlalchemy as sa
from alembic import op

revision = "0014_bill_charge_extra"
down_revision = "0013_taxes"
branch_labels = None
depends_on = None

COLUMNS = (
    ("bill_charge_extra_cents", lambda: sa.Column("bill_charge_extra_cents", sa.Integer(), nullable=False, server_default=sa.text("0"))),
    ("bill_charge_extra_from", lambda: sa.Column("bill_charge_extra_from", sa.Date(), nullable=True)),
)


def _columns(table: str):
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return None
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    columns = _columns("business_profiles")
    if columns is None:
        return
    for name, column in COLUMNS:
        if name not in columns:
            with op.batch_alter_table("business_profiles") as batch:
                batch.add_column(column())


def downgrade() -> None:
    columns = _columns("business_profiles") or set()
    for name, _ in reversed(COLUMNS):
        if name in columns:
            with op.batch_alter_table("business_profiles") as batch:
                batch.drop_column(name)
