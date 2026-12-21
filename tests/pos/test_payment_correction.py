"""Correct payment to biller (BPS-335): a processed bill recorded with the wrong day, channel or amount (a reference
typed by mistake stamped the day it was entered; it was really paid later by GCash with a late charge) is corrected,
and End of day follows: the old day loses it and the day it was paid takes it off the GCash balance."""
import re
from datetime import timedelta

from sqlmodel import Session, select

from app import clock
from app.models import BillRecord, RecordAuditLog
from pos.models import PosWallet
from tests.conftest import ENCODER_PHONE, ENCODER_PIN


def processed_by_mistake(shop) -> BillRecord:
    entered = (clock.now() - timedelta(days=2)).replace(microsecond=0)
    return shop.add(BillRecord(
        txn_datetime=entered, txn_date=entered.date(), account="1234567890", biller="STA MARIA WATER",
        customer_name="SAMPLE CUSTOMER", cp_number="", due_date=entered.date(), bill_amt=950.05, charge=15, total=965.05,
        cash=965, payment_method="CASH", reference="REF-SAMPLE-1", payment_reference="1000", settled_at=entered,
        biller_payout=950.05,
    ))


def gcash_change(shop, day) -> int:
    with Session(shop.engine) as s:
        gcash = s.exec(select(PosWallet).where(PosWallet.provider == "GCASH")).first()
    page = shop.client.get(f"/pos/eod?day={day}").text
    return int(re.search(rf'data-change="(-?\d+)" data-wallet="{gcash.id}"', page).group(1))


def correct(shop, record_id, **change):
    paid = (clock.now() - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M")
    body = {"paid_at": paid, "channel": "GCASH", "payout": 1142.70, "payment_reference": "59C2D78236F2",
            "reason": "reference input error; paid by GCash with late charge and reconnection fee", **change}
    return shop.client.post(f"/api/records/{record_id}/payment-correction", json=body)


def test_a_correction_moves_the_payment_to_the_day_and_channel_it_was_paid(shop):
    bill = processed_by_mistake(shop)
    old_day, today = bill.settled_at.date(), clock.today()
    assert "NOT SET" in shop.client.get(f"/pos/eod?day={old_day}").text  # paid "from nowhere" on the wrong day
    before = gcash_change(shop, today)

    r = correct(shop, bill.id)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["payment_channel"] == "GCASH" and data["biller_payout"] == 1142.70
    assert data["payment_reference"] == "59C2D78236F2" and data["settled_at"].startswith(str(today))
    assert "PAYMENT CORRECTED" in data["notes"] and "RECONNECTION FEE" in data["notes"]

    assert "NOT SET" not in shop.client.get(f"/pos/eod?day={old_day}").text
    assert gcash_change(shop, today) == before - 114_270  # what left the shop's GCash today
    with Session(shop.engine) as s:
        audit = s.exec(select(RecordAuditLog).where(RecordAuditLog.action == "payment_correction")).one()
    assert "channel -→GCASH" in audit.detail and "payout 950.05→1,142.70" in audit.detail and len(audit.detail) <= 255


def test_corrections_that_cant_be_right_are_refused(shop):
    bill = processed_by_mistake(shop)
    future = (clock.now() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
    too_early = (bill.txn_datetime - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
    assert "future" in correct(shop, bill.id, paid_at=future).json()["detail"]
    assert "before the customer paid" in correct(shop, bill.id, paid_at=too_early).json()["detail"]
    assert correct(shop, bill.id, channel="NOPE").status_code == 400
    assert correct(shop, bill.id, reason="x").status_code == 422
    assert correct(shop, bill.id, payout=0).status_code == 422
    with Session(shop.engine) as s:
        unchanged = s.get(BillRecord, bill.id)
    assert unchanged.payment_channel is None and unchanged.biller_payout == 950.05


def test_only_processed_bills_and_only_admins(shop):
    pending = shop.add(BillRecord(
        txn_datetime=clock.now(), txn_date=clock.today(), account="2222222222", biller="STA MARIA WATER",
        customer_name="SAMPLE CUSTOMER", cp_number="", due_date=clock.today(), bill_amt=100, total=115, cash=115,
        reference="REF-SAMPLE-2"))
    assert "only a processed bill" in correct(shop, pending.id, payment_reference="").json()["detail"]
    bill = processed_by_mistake(shop)
    shop.add_user(ENCODER_PHONE, ENCODER_PIN, "encoder", "ENCODER")
    shop.sign_in(ENCODER_PHONE, ENCODER_PIN)
    assert correct(shop, bill.id).status_code in (401, 403)
