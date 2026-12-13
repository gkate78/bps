"""One time rule (BPS-292, DEC-112): every timestamp is the shop's local time, and days are cut on the shop's zone
(app/clock.py), whatever zone the computer is set to. The online server (Docker) runs on UTC."""
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from freezegun import freeze_time

from app import clock
from tests.conftest import ADMIN_PHONE, ADMIN_PIN

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


@contextmanager
def machine_zone(zone: str):
    """Run as if the computer's own time zone were this one."""
    before = os.environ.get("TZ")
    os.environ["TZ"] = zone
    time.tzset()
    try:
        yield
    finally:
        if before is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = before
        time.tzset()


@contextmanager
def shop_time(text: str):
    """Fix the clock at this shop time (freezegun takes UTC)."""
    at = datetime.fromisoformat(text)
    with freeze_time(at - clock.SHOP_TIMEZONE.utcoffset(at)):
        yield


def test_the_clock_is_the_shops_whatever_the_computers_zone():
    with shop_time("2026-11-19 00:30"):
        for zone in ("UTC", "America/New_York", "Asia/Manila"):
            with machine_zone(zone):
                assert clock.now() == datetime(2026, 11, 19, 0, 30)
                assert clock.today().isoformat() == "2026-11-19"


def test_a_sale_just_after_midnight_lands_on_that_days_end_of_day(shop):
    """On a UTC server, 00:30 in the shop is 16:30 the day before: the sale still belongs to the shop's new day."""
    client = shop.client
    with machine_zone("UTC"), shop_time("2026-11-19 00:30"):
        shop.sign_in(ADMIN_PHONE, ADMIN_PIN)
        printing = {"kind": "service", "service_id": 1, "qty": 1, "unit_price": "100"}
        assert client.post("/pos/api/sales", json={"lines": [printing], "cash": "100"}).status_code == 200

        that_day = client.post("/pos/api/eod/2026-11-19", json={"opening_cash": "1000", "counted_cash": "1100"})
        day_before = client.post("/pos/api/eod/2026-11-18", json={"opening_cash": "1000", "counted_cash": "1000"})
    assert that_day.json() == {"expected_cash_cents": 110_000, "difference_cents": 0}
    assert day_before.json() == {"expected_cash_cents": 100_000, "difference_cents": 0}


def test_old_utc_stamps_move_to_shop_time_once(tmp_path, monkeypatch):
    """Migration 0008: the bills side's UTC columns become shop time. A bill saved in local time (its audit row, in
    UTC, is 8 hours earlier) and demo data (stamped with the bill's own time) are left as they were."""
    from tests.pos.test_schema import start_app

    db = tmp_path / "old.db"
    with sqlite3.connect(db) as conn:
        conn.executescript((FIXTURES / "schema_0001_baseline.sql").read_text())
        bill = ("INSERT INTO bill_records (id, txn_datetime, txn_date, account, biller, customer_name, cp_number, bill_amt, "
                "amt2, late_charge, charge, total, cash, change_amt, created_at, updated_at) "
                "VALUES (?, ?, '2026-11-18', '1', 'MERALCO', 'A', '', 100, 0, 0, 15, 115, 115, 0, ?, ?)")
        # saved at 09:00 shop time (01:00 UTC), last edited 10:00 shop time through a UTC save
        conn.execute(bill, (1, "2026-11-18 09:00:00.000000", "2026-11-18 01:00:00.000000", "2026-11-18 02:00:00.000000"))
        # saved at 09:00 (UTC stamp), last edited 11:00 through a save that wrote local time
        conn.execute(bill, (2, "2026-11-18 09:00:00.000000", "2026-11-18 01:00:00.000000", "2026-11-18 11:00:00.000000"))
        # demo data: stamped with the bill's own (local) time
        conn.execute(bill, (3, "2026-11-18 09:00:00.000000", "2026-11-18 09:00:00.000000", "2026-11-18 09:00:00.000000"))
        audit = ("INSERT INTO record_audit_logs (record_id, action, channel, status, created_at) "
                 "VALUES (?, 'update', 'web', 'ok', ?)")
        conn.execute(audit, (1, "2026-11-18 02:00:00.000000"))
        conn.execute(audit, (2, "2026-11-18 03:00:00.000000"))
        conn.execute("INSERT INTO auth_event_logs (event_type, status, created_at) "
                     "VALUES ('signin', 'ok', '2026-11-17 23:15:00.000000')")

    start_app(db, monkeypatch)

    with sqlite3.connect(db) as conn:
        stamps = conn.execute("SELECT id, created_at, updated_at FROM bill_records ORDER BY id").fetchall()
        audits = [r[0] for r in conn.execute("SELECT created_at FROM record_audit_logs ORDER BY id")]
        signin = conn.execute("SELECT created_at FROM auth_event_logs").fetchone()[0]
    assert stamps == [
        (1, "2026-11-18 09:00:00.000000", "2026-11-18 10:00:00.000000"),
        (2, "2026-11-18 09:00:00.000000", "2026-11-18 11:00:00.000000"),
        (3, "2026-11-18 09:00:00.000000", "2026-11-18 09:00:00.000000"),
    ]
    assert audits == ["2026-11-18 10:00:00.000000", "2026-11-18 11:00:00.000000"]
    assert signin == "2026-11-18 07:15:00.000000"  # across midnight: the shop's 11-18


def test_nothing_reads_the_computers_clock_directly():
    """The time is read in one place: a direct now(), utcnow() or today() on datetime or date would follow the computer's
    zone (UTC online) instead of the shop's."""
    root = Path(__file__).resolve().parents[2]
    found = []
    for folder in ("app", "pos", "tests"):
        for path in (root / folder).rglob("*.py"):
            if "migrations" in path.parts or path.name in ("clock.py", "test_time_zone.py"):
                continue
            for n, line in enumerate(path.read_text().splitlines(), 1):
                # any name: `from datetime import date as day` then day.today() reads the computer's date too
                if re.search(r"(?<!clock)\.(now|utcnow|today)\(", line):
                    found.append(f"{path.relative_to(root)}:{n}: {line.strip()}")
    assert found == []


def test_pages_tell_the_browser_the_shops_zone(shop):
    """Date boxes default to the shop's date (static/js/shop_time.js), not the phone's or PC's zone."""
    for page in ("/pos", "/admin/records", "/admin/reports"):
        html = shop.client.get(page).text
        assert '<meta name="shop-timezone" content="Asia/Manila">' in html and "/static/js/shop_time.js" in html
