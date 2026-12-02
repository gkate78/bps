"""Register rights per encoder: user_accounts.register_rights (load, cash_in, cash_out, bills; none by default).

Revision ID: 0003_register_rights
Revises: 0002_money_in_centavos
Create Date: 2026-12-02
"""
import sqlalchemy as sa
from alembic import op

revision = "0003_register_rights"
down_revision = "0002_money_in_centavos"
branch_labels = None
depends_on = None


def _columns(table: str):
    """The table's column names, or None when there is no such table (e.g. a partial old database)."""
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return None
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    columns = _columns("user_accounts")
    if columns is not None and "register_rights" not in columns:
        with op.batch_alter_table("user_accounts") as batch:
            batch.add_column(sa.Column("register_rights", sa.String(length=60), nullable=True))


def downgrade() -> None:
    columns = _columns("user_accounts")
    if columns is not None and "register_rights" in columns:
        with op.batch_alter_table("user_accounts") as batch:
            batch.drop_column("register_rights")
