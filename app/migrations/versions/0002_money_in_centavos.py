"""Money in whole centavos; payouts to the biller fixed when paid.

Every money column of the bills side becomes `<name>_cents` INTEGER (pesos × 100, rounded half-up) instead of
a FLOAT in pesos. bill_records gets biller_payout_cents and bill_payments payout_cents: what left the drawer,
wallet or card when the bill (or the payment) was paid to the biller. For rows already paid they are filled in
here from the biller rules and payment channels as they are on the day this runs.

Safe on any database: a table or column already in the new form is left alone.

Revision ID: 0002_money_in_centavos
Revises: 0001_baseline
Create Date: 2026-11-29
"""
import sqlalchemy as sa
from alembic import op

revision = "0002_money_in_centavos"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None

MONEY = {
    "bill_records": ["bill_amt", "amt2", "late_charge", "charge", "total", "cash", "change_amt", "statement_amt"],
    "biller_rules": ["service_charge", "system_charge_cash", "system_charge_gcash", "system_charge_maya",
                     "system_charge_bayad", "bayad_fee", "system_charge_bpi_cc", "system_charge_bpi", "late_charge"],
    "bill_payments": ["amount"],
    "payment_channels": ["fee", "starting_balance"],
    "payment_channel_entries": ["amount"],
}
PAYOUTS = {"bill_records": "biller_payout", "bill_payments": "payout"}

# The payout rule as it stood when this ran (frozen here on purpose: later code changes must not change it).
CHANNEL_COLUMNS = {"CASH": "system_charge_cash_cents", "GCASH": "system_charge_gcash_cents",
                   "MAYA": "system_charge_maya_cents", "BPI_CC": "system_charge_bpi_cc_cents",
                   "BPI": "system_charge_bpi_cents"}
ALIASES = {"BPICC": "BPI_CC", "BPI CREDIT CARD": "BPI_CC"}


def _columns(bind, table):
    return {c["name"]: c for c in sa.inspect(bind).get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    for table, fields in MONEY.items():
        if table not in tables:
            continue
        cols = _columns(bind, table)
        old = [f for f in fields if f in cols and f"{f}_cents" not in cols]
        payout = PAYOUTS.get(table)
        add_payout = payout and f"{payout}_cents" not in cols
        if not old and not add_payout:
            continue
        # Pesos → centavos while the column still holds decimals; changing the type first would cut the centavos off
        # (rebuilding the table casts each value to INTEGER).
        for f in old:
            op.execute(sa.text(f"UPDATE {table} SET {f} = ROUND({f} * 100) WHERE {f} IS NOT NULL"))
        with op.batch_alter_table(table) as batch:
            for f in old:
                batch.alter_column(f, new_column_name=f"{f}_cents", type_=sa.Integer(), existing_type=cols[f]["type"],
                                   existing_nullable=cols[f]["nullable"])
            if add_payout:
                batch.add_column(sa.Column(f"{payout}_cents", sa.Integer(), nullable=True))
    _fill_payouts(bind, tables)


def _fill_payouts(bind, tables) -> None:
    rules = {}
    if "biller_rules" in tables:
        for r in bind.execute(sa.text("SELECT * FROM biller_rules WHERE is_active = 1")).mappings():
            rules[str(r["biller"] or "").strip().upper()] = r
    channels = {}
    if "payment_channels" in tables:
        channels = {r["code"]: r["fee_cents"] or 0
                    for r in bind.execute(sa.text("SELECT code, fee_cents FROM payment_channels")).mappings()}

    def payout(biller, channel, amount_cents):
        method = str(channel or "").strip().upper().replace("-", "_")
        method = ALIASES.get(method, method)
        rule = rules.get(str(biller or "").strip().upper())
        if method == "BAYAD":
            extra = ((rule["bayad_fee_cents"] or 0) - (rule["system_charge_bayad_cents"] or 0)) if rule else 0
        elif method in channels:
            extra = channels[method]
        else:
            extra = (rule[CHANNEL_COLUMNS[method]] or 0) if rule and method in CHANNEL_COLUMNS else 0
        return int(amount_cents or 0) + int(extra)

    if "bill_records" in tables:
        rows = bind.execute(sa.text(
            "SELECT id, biller, payment_channel, bill_amt_cents FROM bill_records"
            " WHERE settled_at IS NOT NULL AND biller_payout_cents IS NULL"
        )).all()
        for rid, biller, channel, amount in rows:
            bind.execute(sa.text("UPDATE bill_records SET biller_payout_cents = :p WHERE id = :id"),
                         {"p": payout(biller, channel, amount), "id": rid})
    if "bill_payments" in tables:
        rows = bind.execute(sa.text(
            "SELECT p.id, r.biller, p.channel, p.amount_cents FROM bill_payments p"
            " JOIN bill_records r ON r.id = p.record_id WHERE p.payout_cents IS NULL"
        )).all()
        for pid, biller, channel, amount in rows:
            bind.execute(sa.text("UPDATE bill_payments SET payout_cents = :p WHERE id = :id"),
                         {"p": payout(biller, channel, amount), "id": pid})


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    for table, fields in MONEY.items():
        if table not in tables:
            continue
        cols = _columns(bind, table)
        new = [f for f in fields if f"{f}_cents" in cols]
        payout = PAYOUTS.get(table)
        with op.batch_alter_table(table) as batch:
            for f in new:
                batch.alter_column(f"{f}_cents", new_column_name=f, type_=sa.Float(), existing_type=sa.Integer(),
                                   existing_nullable=cols[f"{f}_cents"]["nullable"])
            if payout and f"{payout}_cents" in cols:
                batch.drop_column(f"{payout}_cents")
        for f in new:
            op.execute(sa.text(f"UPDATE {table} SET {f} = {f} / 100.0 WHERE {f} IS NOT NULL"))
