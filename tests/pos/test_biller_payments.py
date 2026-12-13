"""A bill paid to the biller a part at a time: each payment lowers the balance; Pending until fully paid."""
from app import clock

from sqlmodel import Session, select

from app.models import BillerRule, BillPayment, BillRecord
from tests.pos.test_bills import bill

CARD, BANK = "4321000011112222", "BPI CREDIT CARD"


def record(shop) -> BillRecord:
    with Session(shop.engine) as session:
        return session.exec(select(BillRecord)).one()


def test_paying_the_biller_in_parts(shop):
    shop.add(BillerRule(biller=BANK, service_charge=15, account_format="ALPHANUMERIC"))
    client = shop.client
    # The owner's bill, saved with a payment reference as if it were all paid.
    r = client.post("/pos/api/bills", json={"bills": [bill(account=CARD, biller=BANK, amount="10000", payment_reference="REF-OLD")],
                                            "cash": "10000", "personal": "paid"})
    assert r.status_code == 200, r.text
    rec = record(shop)
    assert rec.payment_reference == "REF-OLD" and rec.settled_at is not None

    s = client.get(f"/api/records/{rec.id}/payments").json()
    assert (s["due"], s["paid"], s["balance"], s["items"]) == (10000, 0, 10000, [])

    # The first part: Pending again, the balance goes down.
    r = client.post(f"/api/records/{rec.id}/payments", json={"amount": 4000, "reference": "bpi-1", "channel": "BPI_CC"})
    assert r.status_code == 200, r.text
    assert (r.json()["paid"], r.json()["balance"], r.json()["payment_reference"]) == (4000, 6000, "")
    rec = record(shop)
    assert rec.payment_reference is None and rec.settled_at is None
    row = client.get("/api/records/datatable?draw=1&start=0&length=10").json()["data"][0]
    assert (row["paid_to_biller"], row["biller_due"], row["payment_reference"]) == (4000, 10000, "")
    pending = client.get("/api/records/datatable?draw=1&start=0&length=10&status=pending").json()
    assert pending["recordsFiltered"] == 1

    # More than the balance is refused; the rest makes it Processed with the last reference.
    r = client.post(f"/api/records/{rec.id}/payments", json={"amount": 6000.01})
    assert r.status_code == 400 and "only ₱6,000.00" in r.text
    r = client.post(f"/api/records/{rec.id}/payments", json={"amount": 6000, "reference": "bpi-2", "channel": "BPI_CC",
                                                             "paid_on": clock.today().isoformat()})
    assert r.json()["balance"] == 0
    rec = record(shop)
    assert (rec.payment_reference, rec.payment_channel) == ("BPI-2", "BPI_CC") and rec.settled_at is not None
    assert client.post(f"/api/records/{rec.id}/payments", json={"amount": 1}).status_code == 400  # already paid

    # Removing a payment entered by mistake: Pending again.
    last = client.get(f"/api/records/{rec.id}/payments").json()["items"][-1]
    r = client.delete(f"/api/records/{rec.id}/payments/{last['id']}")
    assert r.json()["balance"] == 6000 and record(shop).payment_reference is None

    # Deleting the bill deletes its payments.
    assert client.delete(f"/api/records/{rec.id}").status_code == 204
    with Session(shop.engine) as session:
        assert session.exec(select(BillPayment)).all() == []


def test_end_of_day_counts_each_payment_to_the_biller(shop):
    shop.add(BillerRule(biller=BANK, service_charge=15, account_format="ALPHANUMERIC"))
    client = shop.client
    client.post("/pos/api/bills", json={"bills": [bill(account=CARD, biller=BANK, amount="10000")], "cash": "10200"})
    rec = record(shop)
    client.post(f"/api/records/{rec.id}/payments", json={"amount": 3000, "channel": "CASH"})
    page = client.get("/pos/eod").text
    assert "3,000.00" in page  # this part paid to the biller in cash today


def test_the_biller_is_paid_the_bill_amount_without_charges(shop):
    from datetime import timedelta

    shop.add(BillerRule(biller="MERALCO", service_charge=15, late_charge=35))
    client = shop.client
    overdue = (clock.today() - timedelta(days=3)).isoformat()
    r = client.post("/pos/api/bills", json={"bills": [bill(amount="1000", due_date=overdue)], "cash": "1050"})
    assert r.status_code == 200, r.text
    rec = record(shop)
    assert (rec.bill_amt, rec.late_charge, rec.charge) == (1000, 35, 15)
    s = client.get(f"/api/records/{rec.id}/payments").json()
    assert (s["due"], s["balance"]) == (1000, 1000)
    r = client.post(f"/api/records/{rec.id}/payments", json={"amount": 1000.01})
    assert r.status_code == 400 and "only ₱1,000.00" in r.text
    r = client.post(f"/api/records/{rec.id}/payments", json={"amount": 1000, "reference": "r1", "channel": "BPI_CC"})
    assert r.json()["balance"] == 0 and r.json()["payment_reference"] == "R1"


def test_end_of_day_pays_the_biller_the_bill_amount_and_system_charge(shop):
    """The service and late charges stay in the drawer; the biller gets the bill amount plus the channel's system charge."""
    from datetime import timedelta

    from app.controllers.bill_controller import biller_payout

    shop.add(BillerRule(biller="MERALCO", service_charge=15, late_charge=35, system_charge_cash=5, system_charge_bayad=2))
    client = shop.client
    overdue = (clock.today() - timedelta(days=3)).isoformat()
    client.post("/pos/api/bills", json={"bills": [bill(amount="1000", due_date=overdue)], "cash": "1050"})
    rec = record(shop)
    client.post(f"/api/records/{rec.id}/payments", json={"amount": 1000, "channel": "CASH"})
    page = client.get("/pos/eod").text
    assert "1,005.00" in page and "1,035.00" not in page
    summary = client.get("/pos/summary").text
    assert "1,005.00" in summary and "1,035.00" not in summary

    maps = {"MERALCO": {"CASH": 5, "BAYAD": 2}, "WATER": {"BAYAD": 3, "BAYAD_FEE": 8}}
    assert biller_payout("meralco", "cash", 1000, maps) == 1005
    assert biller_payout("MERALCO", "BAYAD", 1000, maps) == 998  # no Bayad fee; the rebate comes back to the shop
    assert biller_payout("WATER", "BAYAD", 1000, maps) == 1005  # 1000 + 8 fee taken, 3 rebate back
    assert biller_payout("OTHER", "CASH", 1000, maps) == 1000


def test_bayad_fee_is_saved_in_the_biller_rule(shop):
    client = shop.client
    r = client.post("/admin/settings/biller-rules", data={"biller": "WATER", "service_charge": "15", "system_charge_bayad": "3",
                                                          "bayad_fee": "8", "is_active": "1"}, follow_redirects=False)
    assert r.status_code == 303
    with Session(shop.engine) as session:
        rule = session.exec(select(BillerRule).where(BillerRule.biller == "WATER")).one()
        assert (rule.bayad_fee, rule.system_charge_bayad) == (8, 3)
    assert "Bayad fee" in client.get("/admin/settings").text

    # A bill paid to the biller by Bayad: End of day takes out 1000 + 8 fee − 3 rebate.
    client.post("/pos/api/bills", json={"bills": [bill(biller="WATER", amount="1000")], "cash": "1015"})
    rec = record(shop)
    client.post(f"/api/records/{rec.id}/payments", json={"amount": 1000, "channel": "BAYAD"})
    assert "1,005.00" in client.get("/pos/eod").text


def test_a_bill_already_fully_paid_is_processed(shop):
    """Paid in full before the balance rule changed (it was bill + late charge): Processed with the last payment's reference."""
    shop.add(BillerRule(biller="MERALCO", service_charge=15))
    client = shop.client
    client.post("/pos/api/bills", json={"bills": [bill(amount="1000")], "cash": "1015"})
    rec = record(shop)
    with Session(shop.engine) as session:
        session.add(BillPayment(record_id=rec.id, paid_on=clock.today(), amount=1000, reference="R1", channel="BPI_CC"))
        session.commit()
    assert record(shop).payment_reference is None
    s = client.get(f"/api/records/{rec.id}/payments").json()
    assert (s["balance"], s["payment_reference"], s["payment_channel"]) == (0, "R1", "BPI_CC")
    assert record(shop).settled_at is not None


def test_other_payment_channel_with_a_fee_per_payment(shop):
    """A channel from Settings (e.g. a credit card) takes the amount plus its fee from those funds, whatever the biller."""
    from app.models import PaymentChannel
    from pos.controllers.sheet_refs_controller import channel_for

    shop.add(BillerRule(biller="MERALCO", service_charge=15))
    client = shop.client
    r = client.post("/admin/settings/payment-channels", data={"code": "cc shop", "name": "Shop card", "fee": "12", "is_active": "1"},
                    follow_redirects=False)
    assert r.status_code == 303 and "success" in r.headers["location"]
    assert "error" in client.post("/admin/settings/payment-channels", data={"code": "BPI_CC", "fee": "1"},
                                  follow_redirects=False).headers["location"]
    with Session(shop.engine) as session:
        channel = session.exec(select(PaymentChannel)).one()
        assert (channel.code, channel.name, channel.fee, channel.is_active) == ("CC_SHOP", "Shop card", 12, True)
    page = client.get("/admin/settings").text
    assert "CC_SHOP" in page and "Other Payment Channels" in page
    assert 'value="CC_SHOP">Shop card' in client.get("/admin/records").text

    client.post("/pos/api/bills", json={"bills": [bill(amount="1000")], "cash": "1015"})
    rec = record(shop)
    assert client.post(f"/api/records/{rec.id}/payments", json={"amount": 100, "channel": "NO_SUCH"}).status_code == 400
    r = client.post(f"/api/records/{rec.id}/payments", json={"amount": 1000, "reference": "c1", "channel": "CC_SHOP"})
    assert r.status_code == 200, r.text
    assert record(shop).payment_channel == "CC_SHOP"
    page = client.get("/pos/eod").text
    assert "CC_SHOP" in page and "1,012.00" in page  # ₱1,000 + ₱12 fee taken from the card's funds
    assert channel_for("cc shop", frozenset({"CC_SHOP"})) == "CC_SHOP" and channel_for("cc shop") is None

    # Turned off: no longer offered or accepted.
    client.post("/admin/settings/payment-channels", data={"code": "CC_SHOP", "name": "Shop card", "fee": "12"})
    assert 'value="CC_SHOP"' not in client.get("/admin/records").text


def test_channel_balance_goes_down_with_each_payment_and_up_when_replenished(shop):
    from datetime import timedelta

    from app.models import PaymentChannel

    shop.add(BillerRule(biller="MERALCO", service_charge=15), PaymentChannel(code="CC_SHOP", name="Shop card", fee=12))
    client = shop.client
    page = client.get("/admin/channel-balances").text
    assert "No starting balance yet" in page
    assert "Set the starting balance first" in client.post(
        "/admin/channel-balances/CC_SHOP/entries", data={"amount": "100"}).text

    yesterday = (clock.today() - timedelta(days=1)).isoformat()
    r = client.post("/admin/channel-balances/CC_SHOP/starting", data={"amount": "5000", "as_of": yesterday}, follow_redirects=False)
    assert r.status_code == 303 and "success" in r.headers["location"]

    # Two bills through the card: one paid whole (payment reference entered), one paid in parts.
    client.post("/pos/api/bills", json={"bills": [bill(amount="1000"), bill(account="2222222222", amount="600")], "cash": "1700"})
    with Session(shop.engine) as session:
        first, second = session.exec(select(BillRecord).order_by(BillRecord.id)).all()
    r = client.put(f"/api/records/{first.id}", json={"payment_reference": "CARD-1", "payment_channel": "CC_SHOP"})
    assert r.status_code == 200, r.text
    client.post(f"/api/records/{second.id}/payments", json={"amount": 200, "reference": "card-2", "channel": "CC_SHOP"})

    from app.controllers import channel_balance_controller as cb
    import asyncio
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    async def left():
        engine = create_async_engine(str(shop.engine.url).replace("sqlite://", "sqlite+aiosqlite://"))
        async with AsyncSession(engine) as db:
            return await cb.balance(db, await cb.get_channel(db, "CC_SHOP"))

    b = asyncio.run(left())
    assert (b["used"], b["count"], b["left"]) == (1224, 2, 3776)  # 5000 − (1000 + 12) − (200 + 12)

    r = client.post("/admin/channel-balances/CC_SHOP/entries", data={"kind": "replenish", "amount": "1224", "note": "paid card"},
                    follow_redirects=False)
    assert "success" in r.headers["location"]
    b = asyncio.run(left())
    assert (b["added"], b["left"]) == (1224, 5000)
    page = client.get("/admin/channel-balances").text
    assert "5,000.00" in page and "Replenished" in page and "CARD-1" in page

    # A starting balance set later leaves out what was paid before it.
    tomorrow = (clock.today() + timedelta(days=1)).isoformat()
    client.post("/admin/channel-balances/CC_SHOP/starting", data={"amount": "8000", "as_of": tomorrow})
    b = asyncio.run(left())
    assert (b["used"], b["left"]) == (0, 8000)


def test_a_biller_rule_sets_its_own_fee_for_an_other_channel(shop):
    """A biller's rule can charge its own fee through a channel from Settings (e.g. a credit line): a ₱300 bill
    paid through it with a ₱10 fee for that biller takes ₱310 from its funds; other billers pay the channel's fee."""
    from app.controllers.bill_controller import biller_payout

    client = shop.client
    client.post("/admin/settings/payment-channels", data={"code": "CREDIT", "name": "Credit line", "fee": "2", "is_active": "1"})
    assert "System Charge - Credit line" in client.get("/admin/settings").text
    r = client.post("/admin/settings/biller-rules", data={"biller": "WATER", "service_charge": "15", "channel_fee_CREDIT": "10",
                                                          "is_active": "1"}, follow_redirects=False)
    assert "success" in r.headers["location"]
    client.post("/admin/settings/biller-rules", data={"biller": "MERALCO", "service_charge": "15", "is_active": "1"})
    with Session(shop.engine) as session:
        rules = {r.biller: r for r in session.exec(select(BillerRule)).all()}
        assert rules["WATER"].channel_fees == {"CREDIT": 10} and rules["MERALCO"].channel_fees == {}
    assert "CREDIT 10.00" in client.get("/admin/settings").text
    assert "error" in client.post("/admin/settings/biller-rules", data={"biller": "WATER", "channel_fee_CREDIT": "-1"},
                                  follow_redirects=False).headers["location"]

    client.post("/pos/api/bills", json={"bills": [bill(biller="WATER", amount="300")], "cash": "315"})
    rec = record(shop)
    assert client.post(f"/api/records/{rec.id}/payments", json={"amount": 300, "channel": "CREDIT"}).status_code == 200
    with Session(shop.engine) as session:
        assert session.exec(select(BillPayment)).one().payout == 310

    maps = {"WATER": {"@CREDIT": 10}, "*": {"CREDIT": 2}}
    assert biller_payout("WATER", "CREDIT", 300, maps) == 310
    assert biller_payout("MERALCO", "CREDIT", 300, maps) == 302  # no fee of its own: the channel's

    # Emptying the box goes back to the channel's fee.
    client.post("/admin/settings/biller-rules", data={"biller": "WATER", "service_charge": "15", "is_active": "1"})
    with Session(shop.engine) as session:
        assert session.exec(select(BillerRule).where(BillerRule.biller == "WATER")).one().channel_fees == {}
