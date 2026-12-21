"""A payment reference typed with a bill marks it processed, so an amount typed there by mistake is refused (BPS-334:
the cash received, 1000, saved a water bill as processed)."""
from sqlmodel import Session, select

from app import clock
from app.models import BillerRule, BillRecord
from pos.controllers.bill_checkout_controller import amount_cents

DUE = clock.today().isoformat()


def setup(shop):
    shop.add(BillerRule(biller="STA MARIA WATER", service_charge=15))


def bill(account="1234567890", **extra) -> dict:
    return {"account": account, "biller": "STA MARIA WATER", "customer_name": "SAMPLE CUSTOMER", "cp_number": "",
            "due_date": DUE, "bill_amt": "950.05", **extra}


def sale(shop, *bills, cash="1000"):
    lines = [{"kind": "bill", "qty": 1, "bill": b} for b in bills]
    return shop.client.post("/pos/api/sales", json={"lines": lines, "cash": cash})


def saved(shop) -> list[BillRecord]:
    with Session(shop.engine) as s:
        return list(s.exec(select(BillRecord).order_by(BillRecord.id)).all())


def test_what_reads_as_an_amount():
    assert amount_cents("1000") == 100_000 and amount_cents("1,000.00") == 100_000 and amount_cents("₱965.05") == 96_505
    assert amount_cents("P 965.5") == 96_550
    assert amount_cents("R79780895897992016") is None and amount_cents("263555FSHHH5") is None and amount_cents("") is None


def test_the_cash_received_or_the_bills_amounts_are_refused_as_a_reference(shop):
    setup(shop)
    for typed in ("1000", "1,000.00", "950.05", "965.05", "₱965"):
        r = sale(shop, bill(payment_reference=typed, payment_reference_confirmed=True))
        assert r.status_code == 400 and "same as an amount on this sale" in r.json()["detail"], (typed, r.text)
    r = shop.client.post("/pos/api/bills", json={"bills": [bill(payment_reference="1000")], "cash": "1000"})
    assert r.status_code == 400 and "same as an amount on this sale" in r.json()["detail"]  # bills checkout too
    assert saved(shop) == []


def test_a_real_reference_is_processed_and_a_short_one_needs_confirming(shop):
    setup(shop)
    assert sale(shop, bill(payment_reference="R79780895897992016")).status_code == 200
    r = sale(shop, bill("2222222222", payment_reference="A12"))
    assert r.status_code == 400 and "very short" in r.json()["detail"]
    assert sale(shop, bill("2222222222", payment_reference="A12", payment_reference_confirmed=True)).status_code == 200
    assert sale(shop, bill("3333333333")).status_code == 200  # no reference: pending, as usual
    first, second, third = saved(shop)
    assert first.payment_reference == "R79780895897992016" and first.settled_at is not None
    assert second.payment_reference == "A12" and second.settled_at is not None
    assert not third.settled_at


def test_the_register_form_makes_it_a_deliberate_step(shop):
    page = shop.client.get("/pos").text
    assert 'id="bPaidNow"' in page and 'id="bPayRefField" hidden' in page
    script = shop.client.get("/pos/static/js/bills.js")
    assert script.status_code == 200 and "Will be marked PROCESSED" in script.text and "is very short" in script.text
