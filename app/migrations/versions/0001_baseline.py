"""Baseline: the schema as it stood on 2026-11-29, before Alembic.

Databases made before Alembic are brought to this point by the old startup steps in app/database.py
(`_pre_alembic_columns`, frozen), then stamped with this revision. Every change after it is a revision here.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-11-29
"""

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
