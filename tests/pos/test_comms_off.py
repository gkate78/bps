"""Customer SMS confirmations are off unless COMMS_ENABLED is set: nothing is sent or logged for them."""
from datetime import date

from sqlmodel import Session, select

from app.models import RecordAuditLog


def _bill(shop, account):
    r = shop.client.post("/api/records", json={
        "account": account, "biller": "MERALCO", "customer_name": "SAMPLE", "cp_number": "09171112222",
        "bill_amt": 100, "cash": 200, "payment_method": "CASH", "due_date": date.today().isoformat(),
    })
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _notify_rows(shop, record_id):
    with Session(shop.engine) as s:
        return s.exec(select(RecordAuditLog).where(RecordAuditLog.record_id == record_id,
                                                   RecordAuditLog.action == "notify_customer")).all()


def test_confirmations_off_by_default(shop, monkeypatch):
    monkeypatch.delenv("COMMS_ENABLED", raising=False)
    assert _notify_rows(shop, _bill(shop, "1234567890")) == []


def test_confirmations_on_when_enabled(shop, monkeypatch):
    monkeypatch.setenv("COMMS_ENABLED", "1")
    assert len(_notify_rows(shop, _bill(shop, "1234567891"))) == 1
