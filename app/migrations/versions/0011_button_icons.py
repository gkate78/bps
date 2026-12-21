"""Icons on the register's buttons (BPS-331, BPS-332, BPS-333).

pos_services.icon: the emoji under each service's button, empty for every existing service (guessed from its name until
one is picked). pos_settings.button_labels: what the buttons show, "both" (text and icon) for every shop.
user_accounts.button_labels: a user's own choice, empty (the shop's) for everyone. pos_pay_logos: the logos uploaded
for the Paid with choices (none to start with) (BPS-333).

Revision ID: 0011_button_icons
Revises: 0010_shop_look
Create Date: 2026-12-21
"""
import sqlalchemy as sa
from alembic import op

revision = "0011_button_icons"
down_revision = "0010_shop_look"
branch_labels = None
depends_on = None

# (table, column name, a new Column each time it's asked for)
COLUMNS = (
    ("pos_services", "icon", lambda: sa.Column("icon", sa.String(length=16), nullable=True)),
    ("pos_settings", "button_labels",
     lambda: sa.Column("button_labels", sa.String(length=8), nullable=False, server_default="both")),
    ("user_accounts", "button_labels", lambda: sa.Column("button_labels", sa.String(length=8), nullable=True)),
)


def _columns(table: str):
    """The table's column names, or None when there is no such table (e.g. a partial old database)."""
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return None
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    # The app's start-up may have made it from the models already (create_all runs before the migrations).
    if "pos_pay_logos" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "pos_pay_logos",
            sa.Column("key", sa.String(length=40), primary_key=True, nullable=False),
            sa.Column("data", sa.LargeBinary(), nullable=False),
            sa.Column("mime", sa.String(length=40), nullable=False),
            sa.Column("version", sa.String(length=16), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
    for table, name, column in COLUMNS:
        columns = _columns(table)
        if columns is not None and name not in columns:
            with op.batch_alter_table(table) as batch:
                batch.add_column(column())


def downgrade() -> None:
    if "pos_pay_logos" in sa.inspect(op.get_bind()).get_table_names():
        op.drop_table("pos_pay_logos")
    for table, name, _ in reversed(COLUMNS):
        columns = _columns(table)
        if columns is not None and name in columns:
            with op.batch_alter_table(table) as batch:
                batch.drop_column(name)
