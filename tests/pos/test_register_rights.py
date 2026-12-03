"""Encoders can do loads, cash-ins, cash-outs and bills only once the admin turns each on for them."""
from datetime import date

from tests.conftest import ADMIN_PHONE, ADMIN_PIN, ENCODER_PHONE, ENCODER_PIN
from tests.pos.test_register import ids

LOAD = {"kind": "load", "network_id": 1, "wallet_id": 1, "mobile_no": "09000000001", "amount": "50"}
SERVICE = {"kind": "service", "service_id": 1, "qty": 1, "unit_price": "5"}
CASH_IN = {"kind": "cash_in", "wallet_id": 1, "amount": "500", "customer_mobile": "09000000002", "reference": "r1"}
BILL = {"biller": "MERALCO", "account": "1234567890", "customer_name": "SAMPLE", "bill_amt": "1000",
        "due_date": date.today().isoformat()}


def test_a_new_encoder_does_shop_sales_only(shop):
    encoder = shop.add_user(ENCODER_PHONE, ENCODER_PIN, "encoder", "ANA")
    shop.sign_in(ENCODER_PHONE, ENCODER_PIN)
    c = shop.client
    assert c.post("/pos/api/sales", json={"lines": [SERVICE], "cash": "5"}).status_code == 200
    r = c.post("/pos/api/sales", json={"lines": [SERVICE, LOAD], "cash": "100"})
    assert r.status_code == 403 and "Load" in r.json()["detail"]
    assert c.post("/pos/api/wallet-txns", json=CASH_IN).status_code == 403
    assert c.post("/pos/api/wallet-txns", json={**CASH_IN, "kind": "cash_out", "reference": "r2"}).status_code == 403
    assert c.post("/pos/api/bills", json={"bills": [BILL], "cash": "1100"}).status_code == 403
    page = c.get("/pos").text
    for hidden in ("data-load=", "data-cashin=", "data-cashout=", "data-bill="):
        assert hidden not in page

    # The admin turns on load and cash-in only.
    shop.sign_in(ADMIN_PHONE, ADMIN_PIN)
    settings = c.get("/admin/settings").text
    assert "Encoder Access" in settings and "ANA TEST" in settings
    r = c.post(f"/admin/settings/encoders/{encoder.id}/rights", data={"load": "1", "cash_in": "1"}, follow_redirects=False)
    assert r.status_code == 303
    # The Users window shows what each encoder may do at the register.
    users = {u["phone"]: u for u in c.get("/api/admin/users").json()["users"]}
    assert users[ENCODER_PHONE]["access"] == ["Load", "Cash-in"]
    assert 'id="usersList"' in c.get("/admin/records").text

    shop.sign_in(ENCODER_PHONE, ENCODER_PIN)
    assert c.post("/pos/api/sales", json={"lines": [LOAD], "cash": "100"}).status_code == 200
    r = c.post("/pos/api/wallet-txns", json=CASH_IN)
    assert r.status_code == 200, r.text
    assert c.post("/pos/api/wallet-txns", json={**CASH_IN, "kind": "cash_out", "reference": "r3"}).status_code == 403
    assert c.post("/pos/api/bills", json={"bills": [BILL], "cash": "1100"}).status_code == 403
    page = c.get("/pos").text
    assert "data-load=" in page and "data-cashin=" in page and "data-cashout=" not in page and "data-bill=" not in page


def test_admins_can_do_everything(shop):
    i = ids()
    c = shop.client  # signed in as the admin
    assert c.post("/pos/api/sales", json={"lines": [{**LOAD, "network_id": i["GLOBE"], "wallet_id": i["GCASH"]}], "cash": "100"}).status_code == 200
    page = c.get("/pos").text
    assert "data-bill=" in page and "data-cashin=" in page and "data-cashout=" in page


def test_end_of_day_is_for_one_encoder_at_a_time(shop):
    ana = shop.add_user(ENCODER_PHONE, ENCODER_PIN, "encoder", "ANA")
    ben = shop.add_user("09170000003", ENCODER_PIN, "encoder", "BEN")
    c = shop.client
    today = date.today().isoformat()

    shop.sign_in(ENCODER_PHONE, ENCODER_PIN)
    assert c.get("/pos/eod", follow_redirects=False).headers["location"] == "/pos"
    assert 'href="/pos/eod"' not in c.get("/pos").text
    assert c.post(f"/pos/api/eod/{today}", json={"counted_cash": "0"}).status_code == 403

    shop.sign_in(ADMIN_PHONE, ADMIN_PIN)
    c.post(f"/admin/settings/encoders/{ana.id}/rights", data={"eod": "1"})
    r = c.post(f"/admin/settings/encoders/{ben.id}/rights", data={"eod": "1", "load": "1"}, follow_redirects=False)
    assert "End+of+day+moved+from+ANA+TEST" in r.headers["location"]

    shop.sign_in("09170000003", ENCODER_PIN)  # BEN has the drawer now
    assert c.get("/pos/eod").status_code == 200 and 'href="/pos/eod"' in c.get("/pos").text
    shop.sign_in(ENCODER_PHONE, ENCODER_PIN)  # ANA doesn't any more
    assert c.get("/pos/eod", follow_redirects=False).status_code == 303
