"""Insights include the register's sales: services, load income and GCash/Maya fees, as the Summary counts them."""
from datetime import date

from tests.pos.test_register import ids


def test_insights_include_register_sales(shop):
    client = shop.client
    i = ids()
    r = client.post("/pos/api/sales", json={"lines": [
        {"kind": "service", "service_id": i["ID PICTURE"], "description": "id package", "qty": 1, "unit_price": "80"},
        {"kind": "service", "service_id": i["PRINTING"], "description": "a4 colored", "qty": 3, "unit_price": "15"},
        {"kind": "load", "network_id": i["GLOBE"], "wallet_id": i["GCASH"], "mobile_no": "09181112222", "amount": "59", "is_promo": True},
    ], "cash": "300"})
    assert r.status_code == 200, r.text
    voided = client.post("/pos/api/sales", json={"lines": [
        {"kind": "service", "service_id": i["PRINTING"], "qty": 1, "unit_price": "500"}], "cash": "500"}).json()
    from tests.conftest import ADMIN_PIN

    assert client.post(f"/pos/api/sales/{voided['id']}/void", json={"reason": "test", "admin_pin": ADMIN_PIN}).status_code == 200
    r = client.post("/pos/api/wallet-txns", json={"kind": "cash_in", "wallet_id": i["GCASH"], "amount": "1000",
                                                  "customer_mobile": "09181112222", "reference": "abc1", "tendered": "1100"})
    assert r.status_code == 200, r.text

    today = date.today().isoformat()
    data = client.get("/api/admin/insights", params={"from_date": today, "to_date": today}).json()
    reg = data["register"]
    # services 80 + 45; load income 16 (example ₱15 fee + ₱1 rounding); cash-in fee 25 (example fees); the void doesn't count
    assert reg["totals"] == {"sales": 1, "services": 125.0, "loads": 1, "load_income": 16.0, "cash_ins": 1, "cash_outs": 0,
                             "ewallet_fees": 25.0, "income": 166.0}
    day = reg["trend"][0]
    assert (day["services"], day["load_income"], day["ewallet_fees"], day["transactions"]) == (125.0, 16.0, 25.0, 2)
    assert [(s["service"], s["qty"], s["sales"]) for s in reg["services"]] == [("ID PICTURE", 1, 80.0), ("PRINTING", 3, 45.0)]
    assert reg["networks"][0]["income"] == 16.0
    assert reg["ewallet"][0] == {"kind": "Cash-in", "count": 1, "amount": 1000.0, "fees": 25.0}
    assert "Shop register" in client.get("/admin/insights").text

    # A single biller's insights leave the register out.
    assert client.get("/api/admin/insights", params={"from_date": today, "to_date": today, "biller": "MERALCO"}).json()["register"] is None
