"""The owner's Taxes page (BPS-342, DEC-127): deadlines by rule, the filing log with its files, quarter figures from
BPS, and that nobody but the owner can see any of it. Made-up amounts only."""
from datetime import date

from pos import taxes
from tests.conftest import ENCODER_PHONE, ENCODER_PIN

PDF = b"%PDF-1.4\n% a made-up test file\n"


def test_2027_deadlines_follow_the_rules():
    all_on = taxes.deadlines(2027, {})
    assert len(all_on) == 40
    due = {(d.form, d.period): d.due for d in all_on}
    assert due[("1601-C", "2026-12")] == date(2027, 1, 15)
    assert due[("2551Q", "2026-Q4")] == date(2027, 1, 25)
    assert due[("1601-EQ", "2026-Q4")] == date(2027, 2, 1)  # January 31 is a Sunday
    assert due[("1701", "2026")] == date(2027, 4, 15)
    assert due[("1701Q", "2027-Q1")] == date(2027, 5, 17)  # May 15 is a Saturday
    assert ("0619-E", "2027-03") not in due  # the third month of a quarter goes on the 1601-EQ
    assert ("0605", "2027") not in due  # the registration fee was abolished
    assert [d.due for d in all_on] == sorted(d.due for d in all_on)

    # On the 8% option there's no percentage tax for that year; Q4 of the year before still follows its own choice.
    eight = taxes.deadlines(2027, {2027: taxes.YearChoices(taxes.EIGHT_PERCENT)})
    assert [d.period for d in eight if d.form == "2551Q"] == ["2026-Q4"]
    # No employees and nothing withheld: only the percentage and income tax returns are left.
    bare = taxes.YearChoices(employees=False, expanded=False)
    assert {d.form for d in taxes.deadlines(2027, {2026: bare, 2027: bare})} == {"2551Q", "1701Q", "1701"}


def test_quarter_estimates():
    # ₱100,000, ₱200,000, ₱300,000 in the first three quarters.
    q1, q2, q3 = taxes.quarter_figures(2027, [10_000_000, 20_000_000, 30_000_000])
    assert q1.percentage_tax_cents == 300_000  # 3%
    assert (q1.eight_percent_due_cents, q2.eight_percent_due_cents) == (0, 400_000)  # 8% of (300,000 - 250,000)
    assert q3.year_to_date_cents == 60_000_000 and q3.eight_percent_due_cents == 2_400_000  # 28,000 less Q2's 4,000
    assert q1.start == date(2027, 1, 1) and q3.end == date(2027, 9, 30)


def test_off_until_the_owner_turns_it_on_and_only_the_owner_sees_it(shop):
    client = shop.client
    assert client.get("/pos/taxes").status_code == 404
    assert "Taxes (only you)" in client.get("/admin/settings").text
    r = client.post("/pos/taxes/switch", data={"on": "1"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/pos/taxes"
    page = client.get("/pos/taxes")
    assert page.status_code == 200 and "Taxes 2026" in page.text
    assert 'href="/pos/taxes"' in client.get("/pos").text  # in the owner's menu

    # Another admin, and an encoder: no link, no switch, and every address is Not found.
    shop.add_user("09170000009", "1111", "admin", "OTHER")
    shop.add_user(ENCODER_PHONE, ENCODER_PIN, "encoder", "ENC")
    for phone, pin in (("09170000009", "1111"), (ENCODER_PHONE, ENCODER_PIN)):
        shop.sign_in(phone, pin)
        assert 'href="/pos/taxes"' not in client.get("/pos").text
        assert client.get("/pos/taxes").status_code == 404
        assert client.get("/pos/taxes/due").status_code == 404
        assert client.post("/pos/taxes/switch", data={}).status_code == 404
        assert client.get("/pos/taxes/files/1").status_code == 404
    shop.sign_in("09170000009", "1111")
    assert "Taxes (only you)" not in client.get("/admin/settings").text


def test_filing_log_files_and_reminder(shop):
    client = shop.client
    client.post("/pos/taxes/switch", data={"on": "1"})
    # Turned on today (the test clock, 2026-11-18): earlier deadlines are "before tracking", not overdue.
    assert client.get("/pos/taxes/due").json()["count"] == 0

    form = {"year": "2026", "form": "1701Q", "period": "2026-Q3", "filed_on": "2026-11-16", "amount": "1,234.50",
            "channel": "Maya", "reference": "REF-123", "note": "made-up"}
    r = client.post("/pos/taxes/filings", data=form)
    assert "1701Q 2026-Q3 filed 2026-11-16" in r.text and "late: check" not in r.text  # Nov 15 was a Sunday
    assert "late: check the penalty" in client.post("/pos/taxes/filings", data={**form, "filed_on": "2026-11-17"}).text
    client.post("/pos/taxes/filings", data=form)
    page = client.get("/pos/taxes?year=2026").text
    assert "Filed Nov 16, 2026 · ₱1,234.50 · Maya · ref REF-123" in page

    assert "be in the future" in client.post("/pos/taxes/filings", data={**form, "filed_on": "2026-12-01"}).text
    assert "on this year" in client.post("/pos/taxes/filings", data={**form, "form": "9999"}).text
    assert "Amount paid" in client.post("/pos/taxes/filings", data={**form, "amount": "-5"}).text

    # Files: a PDF is kept and served as it was; anything else is refused.
    from sqlmodel import Session, select
    from pos.models import PosTaxFiling

    with Session(shop.engine) as s:
        filing = s.exec(select(PosTaxFiling)).one()
    ok = client.post(f"/pos/taxes/filings/{filing.id}/files", data={"year": "2026", "kind": "receipt"},
                     files={"upload": ("receipt.pdf", PDF, "application/pdf")})
    assert "Payment receipt kept with 1701Q 2026-Q3" in ok.text
    bad = client.post(f"/pos/taxes/filings/{filing.id}/files", data={"year": "2026", "kind": "receipt"},
                      files={"upload": ("notes.txt", b"plain text", "text/plain")})
    assert "must be a PDF" in bad.text
    served = client.get("/pos/taxes/files/1")
    assert served.content == PDF and served.headers["content-type"] == "application/pdf"
    assert served.headers["x-content-type-options"] == "nosniff"

    # Not filed after all: the record and its file go.
    r = client.post(f"/pos/taxes/filings/{filing.id}/undo", data={"year": "2026"})
    assert "back to not filed" in r.text
    assert client.get("/pos/taxes/files/1").status_code == 404


def test_year_choices_and_quarter_figures_from_sales(shop):
    client = shop.client
    client.post("/pos/taxes/switch", data={"on": "1"})
    # A ₱1,000 service sale today (2026-11-18, Q4).
    r = client.post("/pos/api/sales", json={"lines": [{"kind": "service", "service_id": 6, "qty": 1, "unit_price": "1000"}],
                                            "cash": "1000"})
    assert r.status_code == 200
    page = client.get("/pos/taxes?year=2026").text
    assert "₱1,000.00" in page and "₱30.00" in page  # Q4 gross and its 3%

    r = client.post("/pos/taxes/year", data={"year": "2027", "income_option": "8pct"})
    assert "2027 saved: 8% of gross receipts" in r.text
    page = client.get("/pos/taxes?year=2027").text
    assert "Percentage tax, Q4 2026" in page and "Percentage tax, Q1 2027" not in page
    # The boxes were left unticked: no employees or expanded withholding in 2027; December 2026's still follows 2026.
    assert "Compensation withholding for January 2027" not in page and "Compensation withholding for December 2026" in page
    assert "Choose graduated" in client.post("/pos/taxes/year", data={"year": "2027", "income_option": "x"}).text


def test_no_taxes_page_without_taxes_page_setting(shop, monkeypatch):
    """The online demo doesn't set TAXES_PAGE: no Taxes addresses, no switch in Settings, no menu entry (BPS-347)."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app import branding
    from pos import register_pos

    monkeypatch.setenv("TAXES_PAGE", "0")
    app = FastAPI()
    register_pos(app)
    bare = TestClient(app)
    assert bare.get("/pos/static/css/pos.css").status_code == 200  # the register is there
    assert bare.get("/pos/taxes", follow_redirects=False).status_code == 404  # not there at all
    assert bare.get("/pos/taxes/due", follow_redirects=False).status_code == 404

    shop.client.post("/pos/taxes/switch", data={"on": "1"})  # turned on while the page was there
    assert branding.taxes_link(type("U", (), {"id": branding._owner_id})()) is False
    page = shop.client.get("/admin/settings").text
    assert 'id="taxes"' not in page and "/admin/settings#taxes" not in page
    assert 'href="/pos/taxes"' not in shop.client.get("/pos").text
