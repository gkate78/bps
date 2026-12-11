"""Make databases from before Alembic match the models exactly (checked by tests/pos/test_schema.py):

- pos_wallet_txns.sale_id gets the index the model declares (the column was added later without it);
- customer_accounts keeps one unique index on account, the model's ix_customer_accounts_account
  (uq_customer_account, added by the old startup step and migration 0006, was a second copy);
- bill_records.amount_review becomes VARCHAR like the model (it was added as TEXT; SQLite stores both the same way,
  so no value changes).

Safe on any database: what's already right is left alone. A new database is made from the models and never needs it.

Revision ID: 0007_schema_matches_models
Revises: 0006_startup_data_steps
Create Date: 2026-12-11
"""
import sqlalchemy as sa
from alembic import op

revision = "0007_schema_matches_models"
down_revision = "0006_startup_data_steps"
branch_labels = None
depends_on = None


def _indexes(inspector, table):
    return {ix["name"]: ix for ix in inspector.get_indexes(table)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "pos_wallet_txns" in tables and "ix_pos_wallet_txns_sale_id" not in _indexes(inspector, "pos_wallet_txns"):
        op.create_index("ix_pos_wallet_txns_sale_id", "pos_wallet_txns", ["sale_id"])

    if "customer_accounts" in tables:
        indexes = _indexes(inspector, "customer_accounts")
        model_index = indexes.get("ix_customer_accounts_account")
        if model_index is None or not model_index.get("unique"):
            # Migration 0006 left one account per number, so the unique index can be made.
            if model_index is not None:
                op.drop_index("ix_customer_accounts_account", table_name="customer_accounts")
            op.create_index("ix_customer_accounts_account", "customer_accounts", ["account"], unique=True)
        if "uq_customer_account" in indexes:
            op.drop_index("uq_customer_account", table_name="customer_accounts")

    if "bill_records" in tables:
        column = next((c for c in inspector.get_columns("bill_records") if c["name"] == "amount_review"), None)
        if column is not None and isinstance(column["type"], sa.Text):
            with op.batch_alter_table("bill_records") as batch:
                batch.alter_column("amount_review", type_=sa.String(), existing_type=sa.Text(), existing_nullable=True)


def downgrade() -> None:
    pass  # nothing to undo: the old forms were copies or slips, not choices
