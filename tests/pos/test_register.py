"""The shop register inside BPS: sales, loading, GCash/Maya, job orders, voids, summary, settings."""
from tests.conftest import ALL_RIGHTS, ADMIN_PHONE, ADMIN_PIN, CUSTOMER_PHONE, CUSTOMER_PIN, ENCODER_PHONE, ENCODER_PIN


def test_signed_out_and_customers_are_kept_out(shop):
    client = shop.client
    client.post("/auth/logout")
    assert client.get("/pos", follow_redirects=False).headers["location"] == "/auth/signin"
    assert client.post("/pos/api/sales", json={"lines": []}).status_code == 401
    shop.add_user(CUSTOMER_PHONE, CUSTOMER_PIN, "customer", "JUAN")
    shop.sign_in(CUSTOMER_PHONE, CUSTOMER_PIN)
    assert client.get("/pos", follow_redirects=False).status_code == 403
    assert client.post("/pos/api/sales", json={"lines": []}).status_code == 403
    assert "Shop register" not in client.get("/customer/dashboard").text


def test_bps_pages_link_to_the_register(shop):
    # One header on every page: the shop's name and one row of every page the admin can open.
    r = shop.client.post("/admin/settings/business", data={"business_name": "sample print shop", "business_address": "sample st"},
                         follow_redirects=False)
    assert r.status_code == 303 and "success" in r.headers["location"]
    page = shop.client.get("/dashboard", follow_redirects=True).text
    assert 'href="/pos"' in page and "app-sections" not in page
    assert "Sample Print Shop" in page  # the business profile's name, saved in Settings
    register = shop.client.get("/pos").text
    assert 'aria-current="page">Register<' in register and "data-backup" in register
    for href in ("/admin/records", "/pos/summary", "/admin/insights", "/pos/stock", "/admin/settings", "/admin/database"):
        assert f'href="{href}"' in register
    # Sales, Job orders, Design jobs and Rejects are tabs inside Register, not menu entries.
    menu = register.split('id="appMenu"')[1].split("</nav>")[0]
    assert 'href="/pos/sales"' not in menu and 'href="/pos/rejects"' not in menu
    for tab in ("/pos", "/pos/sales", "/pos/jobs", "/pos/tarp-jobs", "/pos/rejects"):
        page = shop.client.get(tab).text
        assert 'aria-label="Register pages"' in page and 'aria-current="page">Register<' in page
    assert 'aria-label="Register pages"' not in shop.client.get("/pos/eod").text
    # Settings is one menu entry; both its pages share a side menu of every section (BPS-344), each section with its
    # id on the page the menu links to. Reports is the register's report with the bills.
    import re

    pages = {tab: shop.client.get(tab).text for tab in ("/admin/settings", "/pos/settings")}
    for tab, settings in pages.items():
        assert 'class="side-nav"' in settings and 'aria-current="page">Settings<' in settings
        links = re.findall(r'<a href="(/admin/settings|/pos/settings)#([\w-]+)" data-section', settings)
        assert len(links) >= 16
        for page, section in links:
            assert f'id="{section}"' in pages[page], (page, section)
    # Stock and Insights have the same side menu, each link to a section on the page (BPS-346).
    # (Stock without materials yet has no Restock and count or What each item uses.)
    for page, count in (("/pos/stock", 3), ("/admin/insights", 5)):
        html = shop.client.get(page).text
        sections = re.findall(rf'<a href="{page}#([\w-]+)" data-section', html)
        assert 'class="side-nav"' in html and len(sections) == count, (page, sections)
        assert all(f'id="{s}"' in html for s in sections), (page, sections)
    assert shop.client.get("/admin/reports", follow_redirects=False).headers["location"] == "/pos/summary"
    from datetime import date, datetime

    from app.models import BillRecord

    shop.add(BillRecord(txn_datetime=datetime(2026, 11, 5, 9), txn_date=date(2026, 11, 5), account="1234567890",
                        biller="MERALCO", customer_name="SAMPLE", cp_number="", bill_amt=1000, late_charge=0, charge=15,
                        total=1015, cash=1015, reference="REF-1"))  # not paid to the biller yet
    report = shop.client.get("/pos/summary?start=2026-11-01&end=2026-11-30").text
    assert "<h1 class=\"settings-title\">Reports</h1>" in report and "By day" in report
    assert "/admin/records?status=pending&from=2026-11-01&to=2026-11-30" in report
    assert 'id="openReviewBtn"' in shop.client.get("/admin/records").text  # Amounts to review moved to Records


def test_every_staff_member_can_back_up(shop, tmp_path):
    # Back up now is in every staff member's header: a copy of the database next to it, then the Google Sheet if set up.
    shop.add_user(ENCODER_PHONE, ENCODER_PIN, "encoder", "ANA")
    shop.sign_in(ENCODER_PHONE, ENCODER_PIN)
    assert "data-backup" in shop.client.get("/pos").text
    r = shop.client.post("/pos/api/backup").json()
    assert r["ok"] and "isn't set up" in r["message"]
    copies = list((tmp_path / "backups").glob("bills_admin-backup-now-*.db"))
    assert len(copies) == 1 and copies[0].name in r["message"]


def test_receipt_uses_bps_business_profile(shop):
    sale = shop.client.post(
        "/pos/api/sales", json={"lines": [{"kind": "service", "service_id": 1, "qty": 1, "unit_price": "5"}], "cash": "5"}
    ).json()
    receipt = shop.client.get(f"/pos/receipt/sale/{sale['id']}").text
    assert "DITTO DIGITAL PRINTSHOP" in receipt and "SAMPLE ADDRESS" in receipt
    assert "THIS IS NOT AN OFFICIAL RECEIPT" in receipt


def ids():
    """Service/network/wallet ids from the seeded defaults (ids follow seed order)."""
    return {"PRINTING": 1, "ID PICTURE": 4, "TARPAULIN": 6, "INVITATIONS": 7, "GLOBE": 1, "GCASH": 1, "MAYA": 2}


def test_shop_sale_with_services_and_load(shop):
    client = shop.client
    i = ids()
    body = {
        "lines": [
            {"kind": "service", "service_id": i["ID PICTURE"], "description": "id package", "qty": 1, "unit_price": "80"},
            {"kind": "service", "service_id": i["ID PICTURE"], "description": "change attire", "qty": 1, "unit_price": "20"},
            {"kind": "service", "service_id": i["PRINTING"], "description": "a4 colored", "qty": 3, "unit_price": "15"},
            {"kind": "load", "network_id": i["GLOBE"], "wallet_id": i["GCASH"], "mobile_no": "09181112222", "amount": "59", "is_promo": True},
        ],
        "cash": "300",
        "bir_invoice_no": "0123",
    }
    r = client.post("/pos/api/sales", json=body)
    assert r.status_code == 200, r.text
    sale = r.json()
    # 80 + 20 + 45 + promo 59 -> 60 + ₱15 fee = 220; change 80 (example fees in pos/fees.py)
    assert sale["sale_no"] == "S-000001"
    assert sale["change_cents"] == 8_000

    receipt = client.get(f"/pos/receipt/sale/{sale['id']}")
    assert receipt.status_code == 200
    assert "THIS IS NOT AN OFFICIAL RECEIPT" in receipt.text
    assert "220.00" in receipt.text and "ID PACKAGE" in receipt.text and "INVOICE NO. 0123" in receipt.text

    s = client.get("/pos/summary").text
    # income: services 145 + load income 16 (₱15 fee + ₱1 rounding)
    assert "₱161.00" in s
    # GCash balance went down by the actual promo price
    assert "-₱59.00" in s

    # Admin → Database shows the register's tables, amounts in pesos.
    db_view = client.get("/admin/database?table=pos_sales").text
    assert "Shop Sales" in db_view and "S-000001" in db_view and "220.00" in db_view and "total_cents" not in db_view
    assert "A4 COLORED" in client.get("/admin/database?table=pos_sale_lines").text


def test_shop_sale_paid_via_gcash(shop):
    client = shop.client
    i = ids()
    line = {"kind": "service", "service_id": i["PRINTING"], "qty": 4, "unit_price": "25"}
    # reference is required
    r = client.post("/pos/api/sales", json={"lines": [line], "payment_method": "wallet", "pay_wallet_id": i["GCASH"]})
    assert r.status_code == 400 and "reference" in r.json()["detail"]
    r = client.post(
        "/pos/api/sales",
        json={"lines": [line], "payment_method": "wallet", "pay_wallet_id": i["GCASH"], "payment_reference": "gc999"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["change_cents"] == 0
    receipt = client.get(f"/pos/receipt/sale/{r.json()['id']}").text
    assert "PAID VIA GCASH" in receipt and "REF GC999" in receipt and "CHANGE" not in receipt

    s = client.get("/pos/summary").text
    assert "Shop payments received via GCASH" in s
    # GCash balance went up by ₱100; the drawer didn't move
    assert "₱100.00" in s
    assert "Cash drawer change</span>\n        <strong>₱0.00" in s
    assert "paid via GCASH ref GC999" in client.get("/pos/sales").text


def test_suggestions_from_past_sales(shop):
    client = shop.client
    i = ids()

    def sell(desc, price, status_void=False):
        r = client.post(
            "/pos/api/sales",
            json={"lines": [{"kind": "service", "service_id": i["ID PICTURE"], "description": desc, "qty": 1, "unit_price": price}], "cash": "500"},
        )
        if status_void:
            client.post(f"/pos/api/sales/{r.json()['id']}/void", json={"reason": "test", "admin_pin": ADMIN_PIN})

    sell("pds package", "100")
    sell("id package", "80")
    sell("id package", "85")  # latest price wins
    sell("pds pakage", "100", status_void=True)  # voided sales aren't suggested
    sell("50% off promo", "40")

    r = client.get(f"/pos/api/suggest/service?service_id={i['ID PICTURE']}&q=")
    assert [s["description"] for s in r.json()][:1] == ["ID PACKAGE"]  # most used first
    assert r.json()[0]["price_cents"] == 8_500
    assert "PDS PAKAGE" not in [s["description"] for s in r.json()]
    assert [s["description"] for s in client.get(f"/pos/api/suggest/service?service_id={i['ID PICTURE']}&q=pd").json()] == ["PDS PACKAGE"]
    # % is matched literally, not as a wildcard
    assert [s["description"] for s in client.get(f"/pos/api/suggest/service?service_id={i['ID PICTURE']}&q=50%").json()] == ["50% OFF PROMO"]
    assert client.get(f"/pos/api/suggest/service?service_id={i['PRINTING']}&q=").json() == []

    client.post(
        "/pos/api/sales",
        json={"lines": [{"kind": "load", "network_id": i["GLOBE"], "wallet_id": i["GCASH"], "mobile_no": "09181112222", "amount": "100"}],
              "cash": "200", "customer_name": "juan"},
    )
    client.post(
        "/pos/api/wallet-txns",
        json={"kind": "cash_in", "wallet_id": i["GCASH"], "amount": "500", "customer_mobile": "09181113333", "customer_name": "maria", "reference": "r1"},
    )
    found = client.get("/pos/api/suggest/mobile?q=0918111").json()
    assert {m["mobile"]: (m["name"], m["network_id"]) for m in found} == {
        "09181112222": ("JUAN", i["GLOBE"]),
        "09181113333": ("MARIA", None),
    }
    assert found[0]["mobile"] == "09181113333"  # newest first
    assert client.get("/pos/api/suggest/mobile?q=09").json() == []  # needs 3+ digits
    assert client.get("/pos/api/suggest/mobile?q=0918").json() != []


def test_sale_validation(shop):
    client = shop.client
    i = ids()
    line = {"kind": "service", "service_id": i["PRINTING"], "qty": 1, "unit_price": "10"}
    assert client.post("/pos/api/sales", json={"lines": [], "cash": "10"}).status_code == 400
    r = client.post("/pos/api/sales", json={"lines": [line], "cash": "5"})
    assert r.status_code == 400 and "less than the amount due" in r.json()["detail"]
    r = client.post("/pos/api/sales", json={"lines": [{**line, "unit_price": "1.234"}], "cash": "50"})
    assert r.status_code == 400
    bad_load = {"kind": "load", "network_id": i["GLOBE"], "wallet_id": i["GCASH"], "mobile_no": "12345", "amount": "50"}
    assert client.post("/pos/api/sales", json={"lines": [bad_load], "cash": "100"}).status_code == 400


def test_cash_in_and_cash_out(shop):
    client = shop.client
    i = ids()
    r = client.post(
        "/pos/api/wallet-txns",
        json={"kind": "cash_in", "wallet_id": i["GCASH"], "amount": "1000", "customer_mobile": "09181112222", "reference": "abc1", "tendered": "1100"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["change_cents"] == 7_500  # 1,100 - 1,025

    r = client.post(
        "/pos/api/wallet-txns",
        json={"kind": "cash_out", "wallet_id": i["MAYA"], "amount": "1000", "fee_mode": "deducted", "customer_mobile": "09181112222", "reference": "x2"},
    )
    assert r.json()["give_cents"] == 97_500

    r = client.post(
        "/pos/api/wallet-txns",
        json={"kind": "cash_out", "wallet_id": i["MAYA"], "amount": "1500", "fee_mode": "paid_in_cash", "customer_mobile": "09181112222", "reference": "x3"},
    )
    assert r.json()["give_cents"] == 150_000

    # reference is required
    r = client.post(
        "/pos/api/wallet-txns",
        json={"kind": "cash_in", "wallet_id": i["GCASH"], "amount": "100", "customer_mobile": "09181112222", "reference": " "},
    )
    assert r.status_code == 400

    receipt = client.get("/pos/receipt/wallet/3").text
    assert "FEE PAID IN CASH" in receipt and "1,500.00" in receipt

    s = client.get("/pos/summary").text
    # drawer: +1,025 - 975 - (1,500 - 50) = -1,400
    assert "-₱1,400.00" in s
    # fees: 25 + 25 + 50
    assert "₱100.00" in s


def test_a_gcash_maya_reference_is_accepted_only_once(shop):
    client = shop.client
    i = ids()
    out = {"kind": "cash_out", "wallet_id": i["GCASH"], "amount": "1000", "customer_mobile": "09181112222"}
    assert client.post("/pos/api/wallet-txns", json={**out, "reference": "5012 345 678"}).status_code == 200
    assert client.get("/pos/api/wallet-txns/claimed", params={"reference": "5012345678"}).json()["claimed"] is True
    # the same receipt again, typed differently, on the other account, for another amount or as a cash-in
    for changes in ({"reference": "5012345678"}, {"reference": "5012 345 678", "wallet_id": i["MAYA"]},
                    {"reference": "5012345678", "amount": "500"}, {"reference": "5012345678", "kind": "cash_in"}):
        r = client.post("/pos/api/wallet-txns", json={**out, **changes})
        assert r.status_code == 400 and "already used" in r.json()["detail"] and "W-000001" in r.json()["detail"], changes
    # nor to pay for a shop sale
    line = {"kind": "service", "service_id": i["PRINTING"], "qty": 1, "unit_price": "50"}
    paid = {"lines": [line], "payment_method": "wallet", "pay_wallet_id": i["GCASH"]}
    r = client.post("/pos/api/sales", json={**paid, "payment_reference": "5012345678"})
    assert r.status_code == 400 and "already used" in r.json()["detail"]
    # a sale's reference can't then be claimed as a cash-out either
    sale = client.post("/pos/api/sales", json={**paid, "payment_reference": "MY-777"}).json()
    r = client.post("/pos/api/wallet-txns", json={**out, "reference": "my-777"})
    assert r.status_code == 400 and sale["sale_no"] in r.json()["detail"]
    # a voided transaction frees its reference
    r = client.post("/pos/api/wallet-txns/1/void", json={"reason": "wrong amount", "admin_pin": ADMIN_PIN})
    assert r.status_code == 200, r.text
    assert client.get("/pos/api/wallet-txns/claimed", params={"reference": "5012345678"}).json()["claimed"] is False
    assert client.post("/pos/api/wallet-txns", json={**out, "reference": "5012345678"}).status_code == 200


def test_sale_paid_by_gcash_with_a_cash_out_in_the_same_transfer(shop):
    """₱50 load (+₱3) and a ₱1,000 cash-out (+₱25) in one ₱1,078 GCash transfer (example fees)."""
    client = shop.client
    i = ids()
    load = {"kind": "load", "network_id": i["GLOBE"], "wallet_id": i["GCASH"], "mobile_no": "09181112222", "amount": "50"}
    body = {"lines": [load], "payment_method": "wallet", "pay_wallet_id": i["GCASH"], "payment_reference": "7001", "customer_phone": "09181112222"}

    q = client.get("/pos/api/quote/sale-cash-out", params={"due": "53", "sent": "1078"}).json()
    assert (q["amount_cents"], q["fee_cents"], q["give_cents"]) == (102_500, 2_500, 100_000)
    bad = client.get("/pos/api/quote/sale-cash-out", params={"due": "53", "sent": "1083"})
    assert bad.status_code == 400 and "₱1,078.00 sent gives ₱1,000.00 cash" in bad.json()["detail"]
    assert client.get("/pos/api/quote/sale-cash-out", params={"due": "53", "sent": "50"}).status_code == 400
    assert client.post("/pos/api/sales", json={**body, "amount_sent": "1078", "customer_phone": ""}).status_code == 400

    r = client.post("/pos/api/sales", json={**body, "amount_sent": "1,078"})
    assert r.status_code == 200, r.text
    sale = r.json()
    assert sale["cash_out"]["give_cents"] == 100_000 and sale["cash_out"]["fee_cents"] == 2_500

    receipt = client.get(f"/pos/receipt/sale/{sale['id']}").text
    assert "CASH GIVEN" in receipt and "1,000.00" in receipt and "1,078.00" in receipt
    listing = client.get("/pos/sales").text
    assert f"sent with sale {sale['sale_no']}" in listing
    # fees: ₱3 load + ₱25 cash-out
    assert "₱28.00" in client.get("/pos/summary").text

    # the reference is used up by the pair
    r = client.post("/pos/api/wallet-txns", json={"kind": "cash_out", "wallet_id": i["GCASH"], "amount": "500",
                                                  "customer_mobile": "09181112222", "reference": "7001"})
    assert r.status_code == 400 and "already used" in r.json()["detail"]

    # voiding the sale voids its cash-out too
    r = client.post(f"/pos/api/sales/{sale['id']}/void", json={"reason": "wrong amount", "admin_pin": ADMIN_PIN})
    assert r.status_code == 200, r.text
    # a voided receipt isn't reprinted
    r = client.get(f"/pos/receipt/wallet/{sale['cash_out']['txn_no'][2:].lstrip('0')}")
    assert r.status_code == 409 and "was voided" in r.text


def test_mobile_suggestions_include_bill_customers(shop):
    from app.models import Customer

    shop.add(Customer(account="1234567890", biller="MERALCO", customer_name="JUAN DELA CRUZ", phone="09175556666"))
    found = shop.client.get("/pos/api/suggest/mobile?q=09175556666").json()
    assert found == [{"mobile": "09175556666", "name": "JUAN DELA CRUZ", "network_id": None}]


def test_cash_out_with_fee_included(shop):
    """Customer sends ₱6,150 to receive exactly ₱6,000: the fee is ₱150, not ₱165 on ₱6,150 (example fees)."""
    client = shop.client
    i = ids()
    q = client.get("/pos/api/quote/wallet", params={"kind": "cash_out", "amount": "6150", "fee_mode": "included"}).json()
    assert (q["fee_cents"], q["give_cents"]) == (15_000, 600_000)
    bad = client.get("/pos/api/quote/wallet", params={"kind": "cash_out", "amount": "6155", "fee_mode": "included"})
    assert bad.status_code == 400 and "Deduct from payout" in bad.json()["detail"]

    r = client.post(
        "/pos/api/wallet-txns",
        json={"kind": "cash_out", "wallet_id": i["GCASH"], "amount": "6150", "fee_mode": "included", "customer_mobile": "09181112222", "reference": "inc1"},
    )
    assert r.status_code == 200, r.text
    txn = r.json()
    assert txn["give_cents"] == 600_000
    receipt = client.get(f"/pos/receipt/wallet/{txn['id']}").text
    assert "FEE (INCLUDED)" in receipt and "6,150.00" in receipt and "-150.00" in receipt and "6,000.00" in receipt


def test_encoders_see_only_their_own_sales(shop):
    client = shop.client
    i = ids()
    line = {"kind": "service", "service_id": i["PRINTING"], "qty": 1, "unit_price": "5"}
    admin_sale = client.post("/pos/api/sales", json={"lines": [line], "cash": "5"}).json()

    shop.add_user(ENCODER_PHONE, ENCODER_PIN, "encoder", "ANA", rights=ALL_RIGHTS)
    shop.sign_in(ENCODER_PHONE, ENCODER_PIN)
    own_sale = client.post("/pos/api/sales", json={"lines": [line], "cash": "5"}).json()
    own_txn = client.post(
        "/pos/api/wallet-txns",
        json={"kind": "cash_in", "wallet_id": i["GCASH"], "amount": "100", "customer_mobile": "09181112222", "reference": "enc1"},
    ).json()

    listing = client.get("/pos/sales").text
    assert own_sale["sale_no"] in listing and own_txn["txn_no"] in listing
    assert admin_sale["sale_no"] not in listing
    assert "2 transactions" in listing

    shop.sign_in(ADMIN_PHONE, ADMIN_PIN)
    listing = client.get("/pos/sales").text
    assert admin_sale["sale_no"] in listing and own_sale["sale_no"] in listing and "3 transactions" in listing


def test_only_admins_void_and_voids_drop_from_totals(shop):
    client = shop.client
    i = ids()
    # a BPS encoder works the register as a cashier
    shop.add_user(ENCODER_PHONE, ENCODER_PIN, "encoder", "ANA", rights=ALL_RIGHTS)
    shop.sign_in(ENCODER_PHONE, ENCODER_PIN)
    assert client.get("/pos").status_code == 200
    assert client.get("/pos/settings", follow_redirects=False).status_code == 403

    sale = client.post(
        "/pos/api/sales",
        json={"lines": [{"kind": "service", "service_id": i["PRINTING"], "qty": 2, "unit_price": "5"}], "cash": "10"},
    ).json()
    # an encoder can't void, even with the admin's PIN, and sees no Void button
    r = client.post(f"/pos/api/sales/{sale['id']}/void", json={"reason": "wrong item", "admin_pin": ADMIN_PIN})
    assert r.status_code == 403
    assert "data-void-id" not in client.get("/pos/sales").text

    shop.sign_in(ADMIN_PHONE, ADMIN_PIN)
    assert "data-void-id" in client.get("/pos/sales").text
    r = client.post(f"/pos/api/sales/{sale['id']}/void", json={"reason": "wrong item", "admin_pin": ENCODER_PIN})
    assert r.status_code == 400  # must be the signed-in admin's own PIN
    r = client.post(f"/pos/api/sales/{sale['id']}/void", json={"reason": "wrong item", "admin_pin": ADMIN_PIN})
    assert r.status_code == 200
    r = client.post(f"/pos/api/sales/{sale['id']}/void", json={"reason": "again", "admin_pin": ADMIN_PIN})
    assert r.status_code == 400

    s = client.get("/pos/summary").text
    assert "wrong item" in s.lower()
    assert "Approved by KATE TEST" in s
    listing = client.get("/pos/sales").text
    assert "VOIDED" in listing
    # no reprint of a voided sale: the button is disabled and the receipt refused
    assert f'href="/pos/receipt/sale/{sale["id"]}"' not in listing and "Voided: no reprint" in listing
    r = client.get(f"/pos/receipt/sale/{sale['id']}")
    assert r.status_code == 409 and sale["sale_no"] in r.text and "can't be reprinted" in r.text


def test_fee_settings_change_applies(shop):
    client = shop.client
    r = client.post(
        "/pos/settings/fees",
        data={
            "block": "1000", "block_fee": "25",
            "b_min": ["1", "500", ""], "b_max": ["499", "999", ""], "b_fee": ["15", "25", ""],
            "small_max": "50", "small_fee": "5", "promo_round": "10",
        },
        follow_redirects=False,
    )
    assert r.status_code == 303
    q = client.get("/pos/api/quote/wallet?kind=cash_in&amount=1200").json()
    assert q["fee_cents"] == 4_000  # 25 + 15

    # a gap in the brackets is refused and the old fees stay
    client.post(
        "/pos/settings/fees",
        data={"block": "1000", "block_fee": "20", "b_min": ["1", "600"], "b_max": ["499", "999"], "b_fee": ["10", "20"],
              "small_max": "50", "small_fee": "5", "promo_round": "10"},
    )
    assert client.get("/pos/api/quote/wallet?kind=cash_in&amount=1200").json()["fee_cents"] == 4_000


def test_pages_render(shop):
    client = shop.client
    for path in ("/pos", "/pos/sales", "/pos/summary", "/pos/settings", "/pos/jobs", "/pos/eod", "/pos/eod?day=bad",
                 "/pos/sales?kind=wallet&q=x&start=2026-01-01&end=bad"):
        assert client.get(path).status_code == 200, path


def test_job_order_down_payment_then_balance(shop):
    client = shop.client
    i = ids()
    tarp = {"kind": "service", "service_id": i["TARPAULIN"], "description": "3x5 birthday", "qty": 1, "unit_price": "350"}
    invite = {"kind": "service", "service_id": i["INVITATIONS"], "description": "wedding", "qty": 50, "unit_price": "3"}
    job = {"lines": [tarp, invite], "is_job_order": True, "customer_name": "ana cruz", "customer_phone": "09170001111"}

    # validation
    assert client.post("/pos/api/sales", json={**job, "down_payment": "500", "cash": "500"}).status_code == 400  # = total
    assert client.post("/pos/api/sales", json={**job, "customer_name": "", "down_payment": "200", "cash": "200"}).status_code == 400
    load = {"kind": "load", "network_id": i["GLOBE"], "wallet_id": i["GCASH"], "mobile_no": "09181112222", "amount": "50"}
    r = client.post("/pos/api/sales", json={**job, "lines": [tarp, load], "down_payment": "100", "cash": "100"})
    assert r.status_code == 400 and "Load" in r.json()["detail"]

    # total 350 + 150 = 500; down payment 200 from 250 cash
    r = client.post("/pos/api/sales", json={**job, "down_payment": "200", "cash": "250", "promised_date": "2026-11-10"})
    assert r.status_code == 200, r.text
    sale = r.json()
    assert (sale["change_cents"], sale["balance_cents"]) == (5_000, 30_000)
    receipt = client.get(f"/pos/receipt/sale/{sale['id']}").text
    assert "JOB ORDER" in receipt and "DOWN PAYMENT" in receipt and "300.00" in receipt and "READY ON 11/10/2026" in receipt

    jobs = client.get("/pos/jobs").text
    assert "ANA CRUZ" in jobs and "In progress" in jobs and "₱300.00" in jobs
    assert client.post(f"/pos/api/sales/{sale['id']}/job-status", json={"status": "ready"}).status_code == 200
    assert "Ready for pickup" in client.get("/pos/jobs").text

    # part of the balance via GCash, the rest in cash
    r = client.post(f"/pos/api/sales/{sale['id']}/payments", json={"amount": "100", "payment_method": "wallet", "pay_wallet_id": i["GCASH"]})
    assert r.status_code == 400  # reference required
    r = client.post(
        f"/pos/api/sales/{sale['id']}/payments",
        json={"amount": "100", "payment_method": "wallet", "pay_wallet_id": i["GCASH"], "payment_reference": "gc1"},
    )
    gcash_payment = r.json()
    assert gcash_payment["balance_cents"] == 20_000
    assert client.post(f"/pos/api/sales/{sale['id']}/payments", json={"amount": "250", "cash": "500"}).status_code == 400  # over balance
    r = client.post(f"/pos/api/sales/{sale['id']}/payments", json={"cash": "500"})  # blank amount = full balance
    assert r.json()["balance_cents"] == 0 and r.json()["change_cents"] == 30_000
    assert client.post(f"/pos/api/sales/{sale['id']}/payments", json={"cash": "500"}).status_code == 400  # already paid
    assert "ANA CRUZ" not in client.get("/pos/jobs").text  # no longer open
    assert "ANA CRUZ" in client.get("/pos/jobs?show=completed").text

    pay_receipt = client.get(f"/pos/receipt/payment/{r.json()['id']}").text
    assert "PREVIOUSLY PAID" in pay_receipt and "300.00" in pay_receipt and "FULLY PAID" in pay_receipt

    s = client.get("/pos/summary").text
    assert "Down payments received" in s and "Balances collected" in s
    # drawer: 200 down + 200 cash balance; GCash +100
    assert "Cash drawer change</span>\n        <strong>₱400.00" in s
    assert "Shop payments received via GCASH" in s
    listing = client.get("/pos/sales").text
    assert "Job order payment" in listing and "Balance payment for S-000001" in listing

    # voiding the GCash payment puts ₱100 back on the balance
    r = client.post(f"/pos/api/payments/{gcash_payment['id']}/void", json={"reason": "wrong ref", "admin_pin": ADMIN_PIN})
    assert r.status_code == 200
    jobs = client.get("/pos/jobs").text
    assert "ANA CRUZ" in jobs and "₱100.00" in jobs and "Ready for pickup" in jobs

    # voiding the job order voids its remaining payments too
    r = client.post(f"/pos/api/sales/{sale['id']}/void", json={"reason": "cancelled", "admin_pin": ADMIN_PIN})
    assert r.status_code == 200
    assert "ANA CRUZ" not in client.get("/pos/jobs?show=all").text
    s = client.get("/pos/summary").text
    assert "Cash drawer change</span>\n        <strong>₱0.00" in s
    assert client.post(f"/pos/api/sales/{sale['id']}/payments", json={"cash": "100"}).status_code == 400


def test_rename_service_keeps_old_sales(shop):
    client = shop.client
    i = ids()
    client.post("/pos/api/sales", json={"lines": [{"kind": "service", "service_id": i["TARPAULIN"], "qty": 1, "unit_price": "100"}], "cash": "100"})
    r = client.post(f"/pos/settings/services/{i['TARPAULIN']}/rename", data={"name": "tarp printing"}, follow_redirects=False)
    assert r.status_code == 303
    assert "TARP PRINTING" in client.get("/pos").text
    assert "TARPAULIN" in client.get("/pos/receipt/sale/1").text  # old sale keeps its name
    r = client.post(f"/pos/settings/services/{i['TARPAULIN']}/rename", data={"name": "printing"})  # name taken
    assert "PRINTING already exists" in r.text


def test_wallet_load_discount(shop):
    """A wallet with a 2% load discount deducts ₱97.02 for a ₱99 load; the wallet and income use what was deducted."""
    client = shop.client
    i = ids()
    client.post("/pos/settings/wallets/discounts", data={f"discount_{i['GCASH']}": "0", f"discount_{i['MAYA']}": "2"})
    q = client.get(f"/pos/api/quote/load?amount=99&promo=true&wallet_id={i['MAYA']}").json()
    assert q["cost_cents"] == 9_702 and q["total_cents"] == 11_500  # ₱99 promo → ₱100 + ₱15 fee
    assert client.get(f"/pos/api/quote/load?amount=99&promo=true&wallet_id={i['GCASH']}").json()["cost_cents"] == 9_900

    load = {"kind": "load", "network_id": i["GLOBE"], "wallet_id": i["MAYA"], "mobile_no": "09181112222", "amount": "99", "is_promo": True}
    assert client.post("/pos/api/sales", json={"lines": [load], "cash": "115"}).status_code == 200
    # The app showed a different amount once: typed in, it's used instead.
    assert client.post("/pos/api/sales", json={"lines": [{**load, "deducted": "96.50"}], "cash": "115"}).status_code == 200
    bad = client.post("/pos/api/sales", json={"lines": [{**load, "deducted": "120"}], "cash": "115"})
    assert bad.status_code == 400 and "at most ₱108.90 (the load plus 10%)" in bad.text

    s = client.get("/pos/summary").text
    assert "₱193.52" in s  # deducted: 97.02 + 96.50
    assert "₱36.48" in s  # load income: 230 - 193.52
    assert "-₱193.52" in s  # Maya balance

    # Some promos make the app deduct a little more than the load: up to the load plus 10% is taken.
    assert client.get(f"/pos/api/quote/load?amount=99&promo=true&wallet_id={i['MAYA']}").json()["max_deducted_cents"] == 10_890
    assert client.post("/pos/api/sales", json={"lines": [{**load, "deducted": "101"}], "cash": "115"}).status_code == 200
    s = client.get("/pos/summary").text
    assert "₱294.52" in s  # deducted: 97.02 + 96.50 + 101
    assert "-₱294.52" in s  # Maya balance

    # Discounts are set per account in Settings.
    r = client.post("/pos/settings/wallets/discounts", data={f"discount_{i['GCASH']}": "2.5", f"discount_{i['MAYA']}": "3"})
    assert "Discounts saved" in r.text
    assert client.get(f"/pos/api/quote/load?amount=100&wallet_id={i['GCASH']}").json()["cost_cents"] == 9_750
    assert "from 0 to 49.99" in client.post("/pos/settings/wallets/discounts", data={f"discount_{i['MAYA']}": "abc"}).text


def test_old_reconciliation_page_opens_records(shop):
    # Reconciliation was removed: End of day counts the drawer, Records lists pending and processed bills.
    c = shop.client
    for old in ("/admin/reconciliation", "/admin/processing"):
        r = c.get(old, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/admin/records"
    assert c.get("/api/admin/reconciliation-summary").status_code == 404
    assert "/admin/reconciliation" not in c.get("/admin/records").text
