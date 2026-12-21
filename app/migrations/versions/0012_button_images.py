"""Register button pictures in one table: pos_pay_logos becomes pos_button_images (BPS-337).

It held the Paid with logos (BPS-333); now it also holds pictures for the service buttons (key service-<id>).
The app's start-up makes pos_button_images from the models before the migrations run, so when both tables exist
the logos are copied across and the old table dropped; when only the old one exists, it's renamed.

Revision ID: 0012_button_images
Revises: 0011_button_icons
Create Date: 2026-12-21
"""
import sqlalchemy as sa
from alembic import op

revision = "0012_button_images"
down_revision = "0011_button_icons"
branch_labels = None
depends_on = None

COLUMNS = "key, data, mime, version, updated_at"


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    tables = _tables()
    if "pos_pay_logos" not in tables:
        return
    if "pos_button_images" in tables:
        op.execute(f"INSERT OR IGNORE INTO pos_button_images ({COLUMNS}) SELECT {COLUMNS} FROM pos_pay_logos")
        op.drop_table("pos_pay_logos")
    else:
        op.rename_table("pos_pay_logos", "pos_button_images")


def downgrade() -> None:
    tables = _tables()
    if "pos_button_images" in tables and "pos_pay_logos" not in tables:
        op.execute("DELETE FROM pos_button_images WHERE key LIKE 'service-%'")  # the old table had only logos
        op.rename_table("pos_button_images", "pos_pay_logos")
