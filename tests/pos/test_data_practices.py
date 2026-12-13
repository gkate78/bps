"""Money in whole centavos, payouts fixed when paid, and versioned migrations (BPS-288 to BPS-290)."""
import sqlite3
from datetime import date
from app import clock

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
    client.post("/admin/channel-balances/CC_SHOP/starting", data={"amount": "5000", "as_of": clock.today().isoformat()})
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
        from alembic.config import Config
        from alembic.script import ScriptDirectory

        head = ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == (head,)  # brought to the newest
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


def test_startup_data_steps_run_once_as_a_migration(tmp_path):
    """Migration 0006 does once what startup used to do every time: one customer account per account number (with a
    unique index), and names, accounts, notes and references in uppercase. A second run changes nothing."""
    from alembic import command

    from app.migrate import _config

    db = tmp_path / "old.db"
    url = f"sqlite:///{db}"
    with sqlite3.connect(db) as conn:
        conn.executescript("""
            CREATE TABLE customer_accounts (id INTEGER PRIMARY KEY, account VARCHAR(64), biller VARCHAR(120),
                customer_name VARCHAR(160), phone VARCHAR(11));
            CREATE UNIQUE INDEX uq_customer_account_biller ON customer_accounts(account, biller);
            INSERT INTO customer_accounts VALUES (1, '111', 'MERALCO', 'OLD NAME', '09170000001'),
                                                 (2, '111', 'WATER', 'NEW NAME', '09170000001'),
                                                 (3, '222', 'MERALCO', 'OTHER', '09170000002');
            CREATE TABLE user_accounts (id INTEGER PRIMARY KEY, first_name VARCHAR, last_name VARCHAR);
            INSERT INTO user_accounts VALUES (1, ' ana ', 'cruz');
            CREATE TABLE bill_records (id INTEGER PRIMARY KEY, account VARCHAR, biller VARCHAR, customer_name VARCHAR,
                cp_number VARCHAR, notes VARCHAR, reference VARCHAR);
            INSERT INTO bill_records VALUES (1, 'sss1a ', 'meralco', 'juan', '0917', NULL, 'ref-1'),
                                            (2, 'X1', 'WATER', 'MARIA', '0918', 'double payment', NULL);
            CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY);
            INSERT INTO alembic_version VALUES ('0005_biller_channel_fees');
        """)
    command.upgrade(_config(url), "0006_startup_data_steps")
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT id, account, customer_name FROM customer_accounts ORDER BY id").fetchall() == [
            (2, "111", "NEW NAME"), (3, "222", "OTHER")]  # the newest row of each account is kept
        indexes = {r[1]: r[2] for r in conn.execute("PRAGMA index_list(customer_accounts)")}
        assert indexes.get("uq_customer_account") == 1 and "uq_customer_account_biller" not in indexes
        assert conn.execute("SELECT first_name, last_name FROM user_accounts").fetchone() == ("ANA", "CRUZ")
        assert conn.execute("SELECT account, biller, customer_name, notes, reference FROM bill_records ORDER BY id").fetchall() == [
            ("SSS1A", "MERALCO", "JUAN", None, "REF-1"), ("X1", "WATER", "MARIA", "DOUBLE PAYMENT", None)]

    def dump():
        with sqlite3.connect(db) as conn:
            return [conn.execute(f"SELECT * FROM {t} ORDER BY id").fetchall() for t in ("customer_accounts", "user_accounts", "bill_records")]

    before = dump()
    command.downgrade(_config(url), "0005_biller_channel_fees")
    command.upgrade(_config(url), "0006_startup_data_steps")  # again: nothing left to change
    assert dump() == before


def test_text_is_uppercased_when_saved(shop):
    """Every way of saving keeps names, accounts, notes and references uppercase and trimmed (not only the forms)."""
    from datetime import datetime

    with Session(shop.engine) as session:
        session.add(BillRecord(txn_datetime=datetime(2026, 12, 1, 9), txn_date=date(2026, 12, 1), account=" sss1a ",
                               biller="meralco", customer_name="juan dela cruz", cp_number="09170000001", bill_amt=100,
                               total=100, notes="double payment via gcash", reference="ref-x"))
        session.commit()
        record = session.exec(select(BillRecord)).one()
        assert (record.account, record.biller, record.customer_name, record.notes, record.reference) == (
            "SSS1A", "MERALCO", "JUAN DELA CRUZ", "DOUBLE PAYMENT VIA GCASH", "REF-X")
        record.notes = "paid twice "
        session.add(record)
        session.commit()
    with sqlite3.connect(shop.engine.url.database) as conn:
        assert conn.execute("SELECT notes FROM bill_records").fetchone() == ("PAID TWICE",)
