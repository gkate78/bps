"""The owner's Taxes page (BPS-342): business_profiles.tax_page and tax_tracking_from, and the tables pos_tax_years,
pos_tax_filings and pos_tax_files.

Off for every existing shop. The app's start-up may already have made the tables from the models (create_all runs
before the migrations), so each is made only when missing.

Revision ID: 0013_taxes
Revises: 0012_button_images
Create Date: 2026-12-30
"""
import sqlalchemy as sa
from alembic import op

revision = "0013_taxes"
down_revision = "0012_button_images"
branch_labels = None
depends_on = None

COLUMNS = (
    ("tax_page", lambda: sa.Column("tax_page", sa.Boolean(), nullable=False, server_default=sa.false())),
    ("tax_tracking_from", lambda: sa.Column("tax_tracking_from", sa.Date(), nullable=True)),
)


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _columns(table: str):
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return None
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    columns = _columns("business_profiles")
    for name, column in COLUMNS:
        if columns is not None and name not in columns:
            with op.batch_alter_table("business_profiles") as batch:
                batch.add_column(column())
    tables = _tables()
    if "pos_tax_years" not in tables:
        op.create_table(
            "pos_tax_years",
            sa.Column("year", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("income_option", sa.String(length=10), nullable=False),
            sa.Column("employees", sa.Boolean(), nullable=False),
            sa.Column("expanded", sa.Boolean(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
    if "pos_tax_filings" not in tables:
        op.create_table(
            "pos_tax_filings",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("form", sa.String(length=12), nullable=False),
            sa.Column("period", sa.String(length=10), nullable=False),
            sa.Column("due_date", sa.Date(), nullable=False),
            sa.Column("filed_on", sa.Date(), nullable=False),
            sa.Column("amount_cents", sa.Integer(), nullable=False),
            sa.Column("channel", sa.String(length=60), nullable=True),
            sa.Column("reference", sa.String(length=80), nullable=True),
            sa.Column("note", sa.String(length=500), nullable=True),
            sa.Column("updated_by", sa.Integer(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("form", "period", name="uq_pos_tax_filings_form_period"),
        )
    if "pos_tax_files" not in tables:
        op.create_table(
            "pos_tax_files",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("filing_id", sa.Integer(), sa.ForeignKey("pos_tax_filings.id"), nullable=False),
            sa.Column("kind", sa.String(length=12), nullable=False),
            sa.Column("filename", sa.String(length=160), nullable=False),
            sa.Column("mime", sa.String(length=40), nullable=False),
            sa.Column("size", sa.Integer(), nullable=False),
            sa.Column("data", sa.LargeBinary(), nullable=False),
            sa.Column("uploaded_by", sa.Integer(), nullable=False),
            sa.Column("uploaded_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_pos_tax_files_filing_id", "pos_tax_files", ["filing_id"])


def downgrade() -> None:
    tables = _tables()
    for table in ("pos_tax_files", "pos_tax_filings", "pos_tax_years"):
        if table in tables:
            op.drop_table(table)
    columns = _columns("business_profiles")
    for name, _ in reversed(COLUMNS):
        if columns is not None and name in columns:
            with op.batch_alter_table("business_profiles") as batch:
                batch.drop_column(name)
