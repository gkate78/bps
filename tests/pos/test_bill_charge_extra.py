"""An extra service charge on every bill from a set date (BPS-343), set in Settings → Bill charge increase."""
from datetime import timedelta

from sqlmodel import Session, select

from app import clock
from app.controllers.bill_controller import ChargeMap, _compute_charge
from app.models import BillerRule, BillRecord, BusinessProfile, RecordAuditLog
from tests.conftest import ENCODER_PHONE, ENCODER_PIN

TODAY = clock.today()
TOMORROW = TODAY + timedelta(days=1)
NOT_DUE = (TODAY + timedelta(days=5)).isoformat()


def billers(shop):
    shop.add(BillerRule(biller="SAMPLE POWER", service_charge=0), BillerRule(biller="SAMPLE WATER", service_charge=25))


def charge(client, biller="SAMPLE POWER", amount="1000"):
    r = client.get("/pos/api/quote/bill", params={"biller": biller, "amount": amount, "due_date": NOT_DUE})
    assert r.status_code == 200, r.text
    return r.json()["charge_cents"]


def set_extra(client, amount, starts_on=""):
    return client.post("/admin/settings/bill-charge-extra", data={"amount": amount, "starts_on": starts_on},
                       follow_redirects=False)


def profile(shop) -> BusinessProfile:
    with Session(shop.engine) as session:
        return session.exec(select(BusinessProfile)).one()


def test_extra_from_its_start_date_on_every_bill(shop):
    billers(shop)
    before = {(b, a): charge(shop.client, b, a) for b in ("SAMPLE POWER", "SAMPLE WATER") for a in ("1000", "5000")}
    assert before == {("SAMPLE POWER", "1000"): 1_500, ("SAMPLE POWER", "5000"): 3_500,
                      ("SAMPLE WATER", "1000"): 2_500, ("SAMPLE WATER", "5000"): 3_500}

    # Starting tomorrow: today's bills don't change.
    assert set_extra(shop.client, "5", TOMORROW.isoformat()).status_code == 303
    assert {k: charge(shop.client, *k) for k in before} == before

    # Starting today: ₱5 more on every bill, the minimum and the bigger-bill steps alike.
    assert set_extra(shop.client, "5", TODAY.isoformat()).status_code == 303
    assert {k: charge(shop.client, *k) for k in before} == {k: v + 500 for k, v in before.items()}

    bill = {"account": "1234567890", "biller": "SAMPLE POWER", "customer_name": "test customer",
            "cp_number": "09171234567", "due_date": NOT_DUE, "bill_amt": "1000"}
    assert shop.client.post("/pos/api/bills", json={"bills": [bill], "cash": "1100"}).status_code == 200
    with Session(shop.engine) as session:
        (record,) = session.exec(select(BillRecord)).all()
    assert record.charge == 20 and record.total == 1020

    # 0 turns it off.
    assert set_extra(shop.client, "0").status_code == 303
    assert charge(shop.client) == 1_500
    p = profile(shop)
    assert p.bill_charge_extra == 0 and p.bill_charge_extra_from is None
    with Session(shop.engine) as session:
        assert len(session.exec(select(RecordAuditLog).where(RecordAuditLog.action == "bill_charge_extra")).all()) == 3


def test_bills_dated_before_the_start_keep_the_old_charge():
    rules = ChargeMap({"SAMPLE POWER": 0.0}, extra=5, extra_from=TOMORROW)
    assert _compute_charge("SAMPLE POWER", 1000, rules, TODAY) == 15
    assert _compute_charge("SAMPLE POWER", 1000, rules, TOMORROW) == 20
    assert _compute_charge("SAMPLE POWER", 5000, rules, TOMORROW.isoformat()) == 40
    assert rules.extra_rule() == {"amount": 5.0, "from": TOMORROW.isoformat()}
    # A plain map (no extra) works as before.
    assert _compute_charge("SAMPLE POWER", 1000, {"SAMPLE POWER": 0.0}, TOMORROW) == 15


def test_personal_bills_still_have_no_charge(shop):
    billers(shop)
    set_extra(shop.client, "5", TODAY.isoformat())
    r = shop.client.get("/pos/api/quote/bill", params={"biller": "SAMPLE POWER", "amount": "1000",
                                                      "due_date": NOT_DUE, "personal": "1"})
    assert r.status_code == 200 and r.json()["charge_cents"] == 0


def test_settings_checks_and_pages(shop, monkeypatch):
    billers(shop)
    for amount, day in (("-1", TODAY.isoformat()), ("101", TODAY.isoformat()), ("abc", TODAY.isoformat()), ("5", "")):
        r = set_extra(shop.client, amount, day)
        assert r.status_code == 303 and "error=" in r.headers["location"], (amount, day)
    assert profile(shop).bill_charge_extra == 0

    set_extra(shop.client, "5", TOMORROW.isoformat())
    page = shop.client.get("/admin/settings").text
    assert 'id="bill-charge"' in page and TOMORROW.isoformat() in page
    rule = f'{{"amount": 5.0, "from": "{TOMORROW.isoformat()}"}}'
    assert f"window.BILL_CHARGE_EXTRA = {rule};" in shop.client.get("/admin/records").text
    # The Bills-only entry form (without the register) works the charge out in the page too.
    from app.routes import bill_routes

    monkeypatch.setitem(bill_routes.templates.env.globals, "pos_enabled", False)
    assert f"window.BILL_CHARGE_EXTRA = {rule};" in shop.client.get("/entry/form").text
    monkeypatch.setitem(bill_routes.templates.env.globals, "pos_enabled", True)
    assert shop.client.get("/api/records/biller-charges").json()["bill_charge_extra"] == {
        "amount": 5.0, "from": TOMORROW.isoformat()}

    # Encoders can't change it.
    shop.add_user(ENCODER_PHONE, ENCODER_PIN, "encoder", "ENC")
    shop.sign_in(ENCODER_PHONE, ENCODER_PIN)
    assert set_extra(shop.client, "0").status_code in (302, 303, 401, 403)
    assert profile(shop).bill_charge_extra == 5
