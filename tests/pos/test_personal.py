"""Admin's personal transactions: no service charge or fees; paid like a customer, or from shop funds."""
from datetime import date, timedelta

from app.models import BillerRule
from tests.conftest import ALL_RIGHTS, ENCODER_PHONE, ENCODER_PIN

TODAY = date.today()
GLOBE, GCASH = 1, 1


def new_bill(**extra) -> dict:
    return {
        "account": "1234567890",
        "biller": "MERALCO",
        "customer_name": "KATE TEST",
        "cp_number": "09171234567",
        "bill_amt": 1000,
        "cash": 1000,
        "payment_method": "CASH",
        "due_date": (TODAY + timedelta(days=5)).isoformat(),
        **extra,
    }


def load(amount: str, **extra) -> dict:
    return {"kind": "load", "network_id": GLOBE, "wallet_id": GCASH, "mobile_no": "09181112222", "amount": amount, **extra}


def test_personal_bill_has_no_service_charge(shop):
    shop.add(BillerRule(biller="MERALCO", service_charge=15))
    client = shop.client
    register = client.get("/pos").text
    # One Personal choice, the shop sale's (the GCash/Maya and Bills payment tabs had their own).
    assert 'name="personal"' in register and 'name="w_personal"' not in register and 'name="b_personal"' not in register
    # Versioned, so an update isn't run from an old cached script.
    assert "/pos/static/js/register.js?v=" in register and "/pos/static/js/bills.js?v=" in register

    paid =client.post("/api/records", json=new_bill(personal="paid"))
    assert paid.status_code == 201, paid.text
    assert paid.json()["charge"] == 0 and paid.json()["total"] == 1000 and paid.json()["change_amt"] == 0

    shop_funds = client.post("/api/records", json=new_bill(account="1234567891", personal="shop", cash=0)).json()
    assert shop_funds["charge"] == 0 and shop_funds["cash"] == 0 and shop_funds["payment_method"] is None
    assert "FROM SHOP FUNDS" in client.get(f"/api/records/{shop_funds['id']}/receipt").text

    # Later edits keep it free of a service charge.
    edited = client.put(f"/api/records/{shop_funds['id']}", json={"bill_amt": 1200}).json()
    assert edited["charge"] == 0 and edited["total"] == 1200 and edited["personal"] == "shop"

    # Customer bills still get the charge.
    normal = client.post("/api/records", json=new_bill(account="1234567892", cash=1015)).json()
    assert normal["charge"] == 15 and normal["personal"] is None


def test_only_admins_can_enter_personal_transactions(shop):
    shop.add(BillerRule(biller="MERALCO", service_charge=15))
    shop.add_user(ENCODER_PHONE, ENCODER_PIN, "encoder", "ANA", rights=ALL_RIGHTS)
    shop.sign_in(ENCODER_PHONE, ENCODER_PIN)
    client = shop.client
    assert client.post("/api/records", json=new_bill(personal="paid")).status_code == 403
    r = client.post("/pos/api/sales", json={"lines": [load("100")], "personal": "shop"})
    assert r.status_code == 400 and "admin" in r.json()["detail"]
    r = client.post(
        "/pos/api/wallet-txns",
        json={"kind": "cash_in", "wallet_id": GCASH, "amount": "500", "customer_mobile": "09181112222", "reference": "X", "personal": "paid"},
    )
    assert r.status_code == 400
    register = client.get("/pos").text
    assert 'name="personal"' not in register and 'name="b_personal"' not in register


def test_personal_sale_loads_without_fees(shop):
    client = shop.client
    assert client.get("/pos/api/quote/load?amount=59&promo=true&personal=true").json()["total_cents"] == 5_900

    paid = client.post("/pos/api/sales", json={"lines": [load("59", is_promo=True)], "cash": "100", "personal": "paid"})
    assert paid.status_code == 200, paid.text
    assert paid.json()["change_cents"] == 4_100  # ₱59, no fee and no promo rounding

    r = client.post("/pos/api/sales", json={"lines": [load("100")], "personal": "paid", "is_job_order": True, "customer_name": "X", "down_payment": "10"})
    assert r.status_code == 400


def test_personal_from_shop_funds_in_summary_and_end_of_day(shop):
    shop.add(BillerRule(biller="MERALCO", service_charge=15))
    client = shop.client
    printing = {"kind": "service", "service_id": 1, "qty": 1}

    # A customer sale (₱100 cash), then the admin's own from shop funds: ₱200 printing, a ₱100 load,
    # a ₱500 GCash cash-in and a ₱1,000 bill. None of it brings cash in.
    client.post("/pos/api/sales", json={"lines": [{**printing, "unit_price": "100"}], "cash": "100"})
    sale = client.post("/pos/api/sales", json={"lines": [{**printing, "unit_price": "200"}, load("100")], "personal": "shop"})
    assert sale.status_code == 200, sale.text
    receipt = client.get(f"/pos/receipt/sale/{sale.json()['id']}").text
    assert "FROM SHOP FUNDS" in receipt and "CHANGE" not in receipt
    txn = client.post(
        "/pos/api/wallet-txns",
        json={"kind": "cash_in", "wallet_id": GCASH, "amount": "500", "customer_mobile": "09171234567", "reference": "GC9", "personal": "shop"},
    )
    assert txn.status_code == 200, txn.text
    assert txn.json()["change_cents"] == 0
    assert client.post("/api/records", json=new_bill(personal="shop", cash=0)).status_code == 201

    # A personal cash-out can't come from shop funds.
    r = client.post(
        "/pos/api/wallet-txns",
        json={"kind": "cash_out", "wallet_id": GCASH, "amount": "500", "customer_mobile": "09171234567", "reference": "GC10", "personal": "shop"},
    )
    assert r.status_code == 400

    summary = client.get("/pos/summary").text
    # 200 + 100 load + 500 cash-in, and the ₱1,000 bill (as End of day counts it)
    assert "Personal (admin) from shop funds: 3 transactions, ₱1,800.00" in summary

    day = TODAY.isoformat()
    r = client.post(f"/pos/api/eod/{day}", json={"opening_cash": "0", "counted_cash": "100", "wallets": [{"wallet_id": GCASH, "opening": "1000"}]})
    # Only the customer's ₱100 is in the drawer.
    assert r.json() == {"expected_cash_cents": 10_000, "difference_cents": 0}
    page = client.get("/pos/eod").text
    assert "3 personal (admin) transactions paid from shop funds (₱1,800.00)" in page
    # GCash: 1,000 - 100 load - 500 cash-in = 400
    assert "₱400.00" in page


def test_admins_personal_cash_in_and_cash_out_in_the_shop_sale(shop):
    """The admin's own cash-in or cash-out rings up in the shop sale: no fee; a cash-in from shop funds collects nothing."""
    from datetime import date

    from sqlmodel import Session, select

    from pos.models import PosWalletTxn

    c = shop.client
    cash_in = {"kind": "cash_in", "wallet_id": 1, "mobile_no": "09000000001", "amount": "500", "reference": "P1"}
    r = c.post("/pos/api/sales", json={"lines": [cash_in], "personal": "paid", "cash": "500"})
    assert r.status_code == 200, r.text
    assert r.json()["change_cents"] == 0  # ₱500, no fee
    r = c.post("/pos/api/sales", json={"lines": [{**cash_in, "reference": "P2"}], "personal": "shop"})
    assert r.status_code == 200, r.text
    cash_out = {"kind": "cash_out", "wallet_id": 1, "mobile_no": "09000000001", "amount": "300", "reference": "P3"}
    r = c.post("/pos/api/sales", json={"lines": [cash_out], "personal": "paid"})
    assert r.status_code == 200, r.text
    r = c.post("/pos/api/sales", json={"lines": [{**cash_out, "reference": "P4"}], "personal": "shop"})
    assert r.status_code == 400 and "can't be from shop funds" in r.json()["detail"]
    with Session(shop.engine) as s:
        txns = {t.reference: t for t in s.exec(select(PosWalletTxn)).all()}
    assert (txns["P1"].personal, txns["P1"].fee_cents, txns["P1"].collect_cents) == ("paid", 0, 50_000)
    assert (txns["P2"].personal, txns["P2"].collect_cents) == ("shop", 0)
    assert (txns["P3"].personal, txns["P3"].fee_cents, txns["P3"].give_cents) == ("paid", 0, 30_000)
    summary = c.get(f"/pos/summary?start={date.today()}&end={date.today()}")
    assert summary.status_code == 200


def test_the_register_is_one_screen(shop):
    page = shop.client.get("/pos").text
    assert 'id="tab-wallet"' not in page and 'id="tab-bills"' not in page and 'class="tabs"' not in page
    assert "data-cashin=" in page and "data-cashout=" in page and "data-bill=" in page and 'id="billEditor"' in page
