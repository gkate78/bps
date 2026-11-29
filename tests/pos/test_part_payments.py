"""Part payments: a statement (e.g. a credit card bill) paid a part at a time; each part is its own bill."""
from sqlmodel import Session, select

from app.models import BillerRule, BillRecord
from tests.pos.test_bills import DUE, bill

CARD, BANK = "4321000011112222", "BPI CREDIT CARD"


def card(amount, statement="10000", **extra) -> dict:
    return bill(account=CARD, biller=BANK, amount=amount, statement_amt=statement, **extra)


def saved(shop) -> list[BillRecord]:
    with Session(shop.engine) as session:
        return list(session.exec(select(BillRecord).order_by(BillRecord.id)).all())


def test_a_statement_paid_a_part_at_a_time(shop):
    shop.add(BillerRule(biller=BANK, service_charge=15, account_format="ALPHANUMERIC"))
    client = shop.client
    q = client.get("/pos/api/quote/bill", params={"biller": BANK, "account": CARD, "amount": "4000", "statement": "10000",
                                                  "due_date": DUE}).json()
    # Charges are on what's paid now.
    assert q["bill_cents"] == 400_000 and q["total_cents"] > 400_000
    assert q["part"] == {"statement_cents": 1_000_000, "paid_before_cents": 0, "left_after_cents": 600_000}

    r = client.post("/pos/api/bills", json={"bills": [card("4000")], "cash": "4100"})  # cash covers what's paid now
    assert r.status_code == 200, r.text
    (first,) = saved(shop)
    assert (first.bill_amt, first.statement_amt) == (4000, 10000) and first.total < 4100
    receipt = client.get(f"/api/records/{first.id}/receipt?copies=1").text
    assert "PART PAYMENT" in receipt and "10,000.00" in receipt and "6,000.00" in receipt  # statement, left

    # The next visit: the account shows the statement with what's been paid and what's left.
    s = client.get("/pos/api/bills/statement", params={"biller": BANK, "account": CARD}).json()
    assert (s["statement_cents"], s["paid_cents"], s["left_cents"]) == (1_000_000, 400_000, 600_000)
    assert [p["cents"] for p in s["payments"]] == [400_000]

    # The same amount again is not a duplicate for a part payment, but it can't go over what's left.
    assert client.post("/pos/api/bills", json={"bills": [card("4000")], "cash": "4100"}).status_code == 200
    r = client.post("/pos/api/bills", json={"bills": [card("2500")], "cash": "3000"})
    assert r.status_code == 400 and "Only ₱2,000.00 is left" in r.text
    # Two parts in one list count together.
    r = client.post("/pos/api/bills", json={"bills": [card("1500"), card("1000", cp_number="09181234567")], "cash": "3000"})
    assert r.status_code == 400 and "Only ₱500.00 is left" in r.text
    assert client.post("/pos/api/bills", json={"bills": [card("2000")], "cash": "2100"}).status_code == 200
    assert client.get("/pos/api/bills/statement", params={"biller": BANK, "account": CARD}).json() is None  # fully paid
    last = saved(shop)[-1]
    assert "LEFT TO PAY" in (page := client.get(f"/api/records/{last.id}/receipt?copies=1").text) and "0.00" in page

    # A statement amount must be more than what's paid now.
    r = client.post("/pos/api/bills", json={"bills": [card("500", statement="500")], "cash": "600"})
    assert r.status_code == 400 and "must be more than the amount paid now" in r.text


def test_a_part_payment_in_a_shop_sale(shop):
    shop.add(BillerRule(biller=BANK, service_charge=15, account_format="ALPHANUMERIC"))
    r = shop.client.post("/pos/api/sales", json={"lines": [{"kind": "bill", "bill": card("3000")}], "cash": "3015"})
    assert r.status_code in (200, 201), r.text
    (record,) = saved(shop)
    assert (record.bill_amt, record.statement_amt) == (3000, 10000)
    assert "LEFT TO PAY" in shop.client.get(f"/pos/receipt/sale/{r.json()['id']}").text


def test_a_saved_bill_edited_into_a_part_payment(shop):
    """A bill saved for the whole statement, but only part was paid: Bills records → edit, Paying Now."""
    shop.add(BillerRule(biller=BANK, service_charge=15, account_format="ALPHANUMERIC"))
    client = shop.client
    assert client.post("/pos/api/bills", json={"bills": [bill(account=CARD, biller=BANK, amount="10000")], "cash": "10200"}).status_code == 200
    (record,) = saved(shop)
    r = client.put(f"/api/records/{record.id}", json={"bill_amt": 4000, "statement_amt": 10000, "cash": 4100})
    assert r.status_code == 200, r.text
    assert r.json()["statement_amt"] == 10000
    (record,) = saved(shop)
    assert (record.bill_amt, record.statement_amt) == (4000, 10000) and record.total < 4100  # charges on the part
    s = client.get("/pos/api/bills/statement", params={"biller": BANK, "account": CARD}).json()
    assert s["left_cents"] == 600_000
    # Editing it again doesn't count itself; more than the statement is refused.
    assert client.put(f"/api/records/{record.id}", json={"bill_amt": 5000, "statement_amt": 10000, "cash": 5100}).status_code == 200
    r = client.put(f"/api/records/{record.id}", json={"bill_amt": 5000, "statement_amt": 5000, "cash": 5100})
    assert r.status_code == 400 and "must be more than" in r.text
    # Back to a whole bill: statement 0 clears it.
    assert client.put(f"/api/records/{record.id}", json={"bill_amt": 10000, "statement_amt": 0, "cash": 10200}).status_code == 200
    assert saved(shop)[0].statement_amt is None


def test_the_owners_bill_has_no_charges_and_edits_keep_the_charges(shop):
    shop.add(BillerRule(biller=BANK, service_charge=15, late_charge=50, account_format="ALPHANUMERIC"))
    client = shop.client
    overdue = "2026-01-05"
    # The owner's own bill at the register: no service charge and no late charge, even overdue.
    r = client.post("/pos/api/bills", json={"bills": [bill(account=CARD, biller=BANK, amount="5000", due_date=overdue)],
                                            "cash": "5000", "personal": "paid"})
    assert r.status_code == 200, r.text
    (mine,) = saved(shop)
    assert (mine.personal, mine.charge, mine.late_charge, mine.total) == ("paid", 0, 0, 5000)

    # A customer's bill saved with its charges; editing the amount keeps them (not computed again).
    client.post("/pos/api/bills", json={"bills": [bill(account="9999000011112222", biller=BANK, amount="10000", due_date=overdue)],
                                        "cash": "20000"})
    other = saved(shop)[1]
    charge, late = other.charge, other.late_charge
    assert charge > 0 and late == 50
    client.put(f"/api/records/{other.id}", json={"bill_amt": 4000, "statement_amt": 10000, "cash": 5000})
    edited = saved(shop)[1]
    assert (edited.charge, edited.late_charge, edited.total) == (charge, late, 4000 + charge + late)
    # Marked as the owner's bill in the edit: the charges go.
    r = client.put(f"/api/records/{other.id}", json={"personal": "paid", "cash": 4000})
    assert r.status_code == 200, r.text
    edited = saved(shop)[1]
    assert (edited.personal, edited.charge, edited.late_charge, edited.total) == ("paid", 0, 0, 4000)
