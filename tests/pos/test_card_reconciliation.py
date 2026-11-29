"""Card payments in BPS checked against a (made-up) BPI analytics database of card statements."""
import json
import sqlite3
from datetime import date, datetime

from app import database as app_database
from app.models import BillRecord, PaymentChannel

BPI_SCHEMA = """
CREATE TABLE statements (id INTEGER PRIMARY KEY, account_id TEXT, account_type TEXT, account_name TEXT, file TEXT,
    sha256 TEXT, period_start TEXT, period_end TEXT, opening_balance REAL, closing_balance REAL, meta TEXT, checks TEXT);
CREATE TABLE transactions (id INTEGER PRIMARY KEY, statement_id INTEGER, account_id TEXT, account_type TEXT,
    txn_date TEXT, post_date TEXT, description TEXT, details TEXT, ref TEXT, cardholder TEXT, amount REAL, balance REAL,
    category TEXT, kind TEXT);
"""


def bpi_db(path, lines):
    con = sqlite3.connect(path)
    con.executescript(BPI_SCHEMA)
    con.execute("INSERT INTO statements (id, account_id, account_type, period_end, closing_balance, checks) VALUES "
                "(1, '000011112222', 'card', '2026-10-31', 5000, '[\"ok new charges\"]')")
    for txn_date, desc, amount, kind in lines:
        con.execute("INSERT INTO transactions (statement_id, account_type, txn_date, description, amount, kind) "
                    "VALUES (1, 'card', ?, ?, ?, ?)", (txn_date, desc, amount, kind))
    con.commit()
    con.close()


def bill(account, amount, on, **kw):
    return BillRecord(txn_date=on, txn_datetime=datetime.combine(on, datetime.min.time()), account=account,
                      biller="MERALCO", customer_name="SAMPLE", cp_number="", due_date=on, bill_amt=amount, total=amount,
                      cash=amount, reference=f"REF-{account[-4:]}", **kw)


def test_card_lines_are_matched_to_bps_payments(shop, tmp_path, monkeypatch):
    monkeypatch.setattr(app_database, "DATABASE_DIR", str(tmp_path))
    shop.add(PaymentChannel(code="CC_SHOP", name="Shop card", fee=10))
    paid = datetime(2026, 10, 20, 10, 0)
    shop.add(
        bill("1000000001", 1000, date(2026, 10, 20), payment_channel="CC_SHOP", settled_at=paid, payment_reference="P1"),
        bill("1000000002", 500, date(2026, 10, 18), payment_channel="CC_SHOP", settled_at=paid, payment_reference="P2"),
        bill("1000000003", 700, date(2026, 10, 10)),  # paid by card, but the card wasn't recorded
        bill("1000000004", 300, date(2026, 10, 10)),
        bill("1000000005", 250, date(2026, 10, 25), payment_channel="CC_SHOP", settled_at=datetime(2026, 10, 25, 9), payment_reference="P5"),
        bill("1000000006", 400, date(2026, 11, 2), payment_channel="CC_SHOP", settled_at=datetime(2026, 11, 2, 9), payment_reference="P6"),
    )
    bpi_db(tmp_path / "bpi.db", [
        ("2026-10-20", "Bp Meralc 01000000001", -1010.00, "spend"),  # bill + fee
        ("2026-10-21", "Bp Meralc 01000000002", -500.00, "spend"),  # bill only: fee differs
        ("2026-10-12", "Bp Meralc 01000000003", -700.00, "spend"),
        ("2026-10-12", "Bp Meralc 01000000004", -333.00, "spend"),
        ("2026-10-15", "Bp Meralc 09999999999", -100.00, "spend"),
        ("2026-10-16", "Payment - Thank You", 2000.00, "own-transfer"),
    ])
    (tmp_path / "bpi_link.json").write_text(json.dumps({"bpi_db": str(tmp_path / "bpi.db"), "cards": {"2222": "CC_SHOP"}}))

    page = shop.client.get("/admin/card-reconciliation?statement=CC_SHOP:2026-10-31")
    assert page.status_code == 200, page.text

    from app.controllers import card_reconcile_controller as cr

    import asyncio

    async def run():
        async with app_database.AsyncSessionLocal() as db:
            return await cr.build(db)

    data = asyncio.run(run())
    card = data["cards"][0]
    st = card["statements"][0]
    status = {line.account[-1]: line.status for line in st.lines}
    assert status == {"1": "matched", "2": "fee differs", "3": "bill not marked", "4": "amount differs", "9": "no bill"}
    assert st.other_count == 1
    assert [p["payment_reference"] for p in st.missing] == ["P5"]  # paid in the period, not on the statement
    assert [p["payment_reference"] for p in card["waiting"]] == ["P6"]  # after the statement
    assert st.needs_a_look == 4
    assert "Fee differs" in page.text and "No BPS bill" in page.text


def test_page_explains_the_setup_when_not_linked(shop, tmp_path, monkeypatch):
    monkeypatch.setattr(app_database, "DATABASE_DIR", str(tmp_path))
    page = shop.client.get("/admin/card-reconciliation")
    assert page.status_code == 200
    assert "bpi_link.json" in page.text


def test_one_card_used_through_two_channels(shop, tmp_path, monkeypatch):
    monkeypatch.setattr(app_database, "DATABASE_DIR", str(tmp_path))
    shop.add(PaymentChannel(code="CC_APP", name="Card through an app", fee=10))
    paid = datetime(2026, 10, 20, 10, 0)
    shop.add(
        bill("2000000001", 1000, date(2026, 10, 20), payment_channel="BPI_CC", settled_at=paid, payment_reference="D1"),
        bill("2000000002", 800, date(2026, 10, 20), payment_channel="CC_APP", settled_at=paid, payment_reference="A1"),
    )
    bpi_db(tmp_path / "bpi.db", [
        ("2026-10-20", "Bp Meralc 02000000001", -1000.00, "spend"),  # direct: the bill amount
        ("2026-10-20", "Bp Meralc 02000000002", -810.00, "spend"),  # through the app: bill + fee
    ])
    (tmp_path / "bpi_link.json").write_text(json.dumps({"bpi_db": str(tmp_path / "bpi.db"), "cards": {"2222": ["BPI_CC", "CC_APP"]}}))

    from app.controllers import card_reconcile_controller as cr

    import asyncio

    async def run():
        async with app_database.AsyncSessionLocal() as db:
            return await cr.build(db)

    data = asyncio.run(run())
    assert len(data["cards"]) == 1
    st = data["cards"][0]["statements"][0]
    assert [line.status for line in st.lines] == ["matched", "matched"]
    assert st.needs_a_look == 0
    page = shop.client.get("/admin/card-reconciliation")
    assert "BPI_CC, CC_APP with a ₱10.00 fee per payment" in page.text
