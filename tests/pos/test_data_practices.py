"""Money in whole centavos, payouts fixed when paid, and versioned migrations (BPS-288 to BPS-290)."""
import sqlite3
from datetime import date

from sqlmodel import Session, select

from app.models import BillerRule, BillPayment, BillRecord, PaymentChannel
from tests.pos.test_bills import bill

CARD = "CC_SHOP"


def test_money_is_stored_in_whole_centavos(shop):
    shop.add(BillerRule(biller="MERALCO", service_charge=15.5))
    r = shop.client.post("/pos/api/bills", json={"bills": [bill(amount="1923.46")], "cash": "2000"})
    assert r.status_code == 200, r.text
    with sqlite3.connect(shop.engine.url.database) as conn:
        row = conn.execute("SELECT bill_amt_cents, charge_cents, total_cents, typeof(total_cents) FROM bill_records").fetchone()
        assert row == (192346, 1550, 193896, "integer")
        assert conn.execute("SELECT service_charge_cents FROM biller_rules").fetchone() == (1550,)
        cols = {r[1]: r[2] for r in conn.execute("PRAGMA table_info(bill_records)")}
        assert cols["total_cents"] == "INTEGER" and "total" not in cols
    with Session(shop.engine) as session:
        record = session.exec(select(BillRecord)).one()
        assert (record.bill_amt, record.total) == (1923.46, 1938.96)  # the code still reads pesos
        record.cash = 1000.005  # half-up to the centavo
        session.add(record)
        session.commit()
    with sqlite3.connect(shop.engine.url.database) as conn:
        assert conn.execute("SELECT cash_cents FROM bill_records").fetchone() == (100001,)


def test_payout_is_fixed_when_paid(shop):
    """Changing a fee later doesn't rewrite what End of day and Card balances showed for earlier payments."""
    shop.add(BillerRule(biller="MERALCO", service_charge=15), PaymentChannel(code=CARD, name="Shop card", fee=12))
    client = shop.client
    client.post("/pos/api/bills", json={"bills": [bill(amount="1000"), bill(account="2222222222", amount="600")], "cash": "1700"})
    with Session(shop.engine) as session:
        first, second = session.exec(select(BillRecord).order_by(BillRecord.id)).all()
        assert first.biller_payout is None  # not paid to the biller yet
    client.put(f"/api/records/{first.id}", json={"payment_reference": "CARD-1", "payment_channel": CARD})
    client.post(f"/api/records/{second.id}/payments", json={"amount": 200, "reference": "card-2", "channel": CARD})
    with Session(shop.engine) as session:
        assert session.get(BillRecord, first.id).biller_payout == 1012
        assert session.exec(select(BillPayment)).one().payout == 212

    # The card's fee goes up: the payments already made keep what they took.
    client.post("/admin/settings/payment-channels", data={"code": CARD, "name": "Shop card", "fee": "40", "is_active": "1"})
    page = client.get("/pos/eod").text
    assert "1,224.00" in page  # 1,012 + 212, not 1,040 + 240
    client.post("/admin/channel-balances/CC_SHOP/starting", data={"amount": "5000", "as_of": date.today().isoformat()})
    assert "3,776.00" in client.get("/admin/channel-balances").text

    # Unpaid again (reference removed): no payout.
    client.put(f"/api/records/{first.id}", json={"payment_reference": ""})
    with Session(shop.engine) as session:
        assert session.get(BillRecord, first.id).biller_payout is None


def test_migration_from_pesos_to_centavos_and_back(tmp_path):
    """An old-style database (FLOAT pesos) is migrated without losing a centavo, and can be taken back."""
    from alembic import command

    from app.migrate import _config, database_state, run_migrations

    db = tmp_path / "old.db"
    url = f"sqlite:///{db}"
    with sqlite3.connect(db) as conn:
        conn.executescript("""
            CREATE TABLE bill_records (id INTEGER PRIMARY KEY, biller VARCHAR, account VARCHAR, payment_channel VARCHAR,
                settled_at DATETIME, bill_amt FLOAT NOT NULL DEFAULT 0, amt2 FLOAT NOT NULL DEFAULT 0,
                late_charge FLOAT NOT NULL DEFAULT 0, charge FLOAT NOT NULL DEFAULT 0, total FLOAT NOT NULL DEFAULT 0,
                cash FLOAT NOT NULL DEFAULT 0, change_amt FLOAT NOT NULL DEFAULT 0, statement_amt FLOAT);
            CREATE TABLE biller_rules (id INTEGER PRIMARY KEY, biller VARCHAR, is_active BOOLEAN, service_charge FLOAT,
                system_charge_cash FLOAT, system_charge_gcash FLOAT, system_charge_maya FLOAT, system_charge_bayad FLOAT,
                bayad_fee FLOAT, system_charge_bpi_cc FLOAT, system_charge_bpi FLOAT, late_charge FLOAT);
            INSERT INTO biller_rules VALUES (1, 'MERALCO', 1, 15, 2.5, 0, 0, 6, 0, 0, 0, 35);
            INSERT INTO bill_records VALUES (1, 'MERALCO', '1', 'CASH', '2026-11-01 10:00', 1923.46, 35, 0, 15, 1938.46,
                2000, 61.54, NULL);
            INSERT INTO bill_records VALUES (2, 'MERALCO', '2', 'BAYAD', '2026-11-01 11:00', 843.16, 0, 0, 15, 858.16,
                900, 41.84, 2000.01);
            INSERT INTO bill_records VALUES (3, 'MERALCO', '3', NULL, NULL, 0.29, 0, 0, 0, 0.29, 0.29, 0, NULL);
        """)
    assert database_state(url) == "pre_alembic"
    run_migrations(url, str(db), "pre_alembic")
    with sqlite3.connect(db) as conn:
        rows = conn.execute("SELECT bill_amt_cents, total_cents, change_amt_cents, statement_amt_cents, biller_payout_cents"
                            " FROM bill_records ORDER BY id").fetchall()
        assert rows == [(192346, 193846, 6154, None, 192596),  # cash: + 2.50 system charge
                        (84316, 85816, 4184, 200001, 83716),   # Bayad: − 6.00 rebate
                        (29, 29, 0, None, None)]               # not paid to the biller yet
        assert conn.execute("SELECT service_charge_cents, system_charge_cash_cents FROM biller_rules").fetchone() == (1500, 250)
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == ("0005_biller_channel_fees",)
        # Biller rules start with no fees of their own for the other payment channels.
        assert conn.execute("SELECT channel_fees_json FROM biller_rules").fetchone() == ("{}",)
        # amt2 was an old copy of the late charge: dropped, after copying one kept only there.
        assert "amt2_cents" not in {r[1] for r in conn.execute("PRAGMA table_info(bill_records)")}
        assert [r[0] for r in conn.execute("SELECT late_charge_cents FROM bill_records ORDER BY id")] == [3500, 0, 0]
    assert len(list((tmp_path / "backups").glob("old-before-migration-*.db"))) == 1
    assert database_state(url) == "managed"
    run_migrations(url, str(db), "managed")  # nothing left to do: no second backup
    assert len(list((tmp_path / "backups").glob("*.db"))) == 1

    command.downgrade(_config(url), "0001_baseline")
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT bill_amt, total, statement_amt FROM bill_records ORDER BY id").fetchall() == [
            (1923.46, 1938.46, None), (843.16, 858.16, 2000.01), (0.29, 0.29, None)]
