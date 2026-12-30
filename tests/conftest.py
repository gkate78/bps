"""
Test setup: the BPS app (with the shop register on) against a temporary database per test.
Staff accounts and records are added with a plain SQLModel session on the same file.
"""
import os
from datetime import datetime
from app import clock

os.environ.setdefault("POS_ENABLED", "1")
os.environ.setdefault("TAXES_PAGE", "1")  # the owner's Taxes page, as on the shop computer (BPS-347)
os.environ.setdefault("SESSION_SECRET", "tests-only-session-secret")  # main refuses to start without one (BPS-340)

# Every test runs on the same day and time (BPS-319), so results don't depend on when they're run. The clock still
# ticks from there (sessions, ordering). Run the suite on another day to check day, month and year boundaries:
#   BPS_TEST_CLOCK="2026-12-31 10:00" venv/bin/python -m pytest -q
TEST_CLOCK = os.environ.get("BPS_TEST_CLOCK", "2026-11-18 10:00:00")  # a Wednesday in the middle of a month

import pytest  # noqa: E402
from freezegun import freeze_time  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402
from sqlmodel import Session, create_engine  # noqa: E402

from app import database as app_database  # noqa: E402
from app.clock import SHOP_TIMEZONE  # noqa: E402
from app.auth import hash_pin  # noqa: E402
from app.models import BusinessProfile, UserAccount  # noqa: E402

ADMIN_PHONE, ADMIN_PIN = "09171234567", "8642"
ENCODER_PHONE, ENCODER_PIN = "09170000001", "1357"
CUSTOMER_PHONE, CUSTOMER_PIN = "09170000002", "2468"
ALL_RIGHTS = "load,cash_in,cash_out,bills,eod"


# freezegun takes the time as UTC. The test clock is the shop's time (app/clock.py, BPS-292), so it's turned into
# UTC first. Tests read the time from app.clock like the app does, never clock.now() or clock.today().
_shop_time = datetime.fromisoformat(TEST_CLOCK)
_clock = freeze_time(_shop_time - SHOP_TIMEZONE.utcoffset(_shop_time), tick=True)


def _load_app_code() -> None:
    """Every app module, loaded before the clock is frozen: models and schemas made after it would see freezegun's
    stand-in datetime class instead of the real one (pydantic can't describe it)."""
    import importlib
    import pkgutil

    import app
    import pos

    importlib.import_module("main")
    for package in (app, pos):
        for module in pkgutil.walk_packages(package.__path__, f"{package.__name__}."):
            if ".migrations" not in module.name:
                importlib.import_module(module.name)


def pytest_configure(config):
    """Before the test files are read, so their TODAY constants use the same clock as the app."""
    _load_app_code()
    _clock.start()


def pytest_unconfigure(config):
    _clock.stop()


def pytest_report_header(config):
    return f"clock: {TEST_CLOCK} (BPS_TEST_CLOCK)"


class Shop:
    """Test helper: a client plus direct database access."""

    def __init__(self, client: TestClient, db_url: str):
        self.client = client
        self.engine = create_engine(db_url)

    def add(self, *rows):
        with Session(self.engine) as session:
            for row in rows:
                session.add(row)
            session.commit()
            for row in rows:
                session.refresh(row)
        return rows[0] if len(rows) == 1 else rows

    def add_user(self, phone: str, pin: str, role: str, first_name: str, rights: str | None = None):
        """rights: an encoder's register rights, e.g. ALL_RIGHTS (none by default, as for a new encoder)."""
        pin_hash, pin_salt = hash_pin(pin)
        return self.add(UserAccount(first_name=first_name, last_name="TEST", phone=phone, pin_hash=pin_hash, pin_salt=pin_salt,
                                    role=role, register_rights=rights))

    def sign_in(self, phone: str, pin: str):
        self.client.post("/auth/logout")
        r = self.client.post("/auth/signin", data={"phone": phone, "pin": pin}, follow_redirects=False)
        assert r.status_code == 303, r.text
        return r


@pytest.fixture()
def shop(tmp_path, monkeypatch):
    path = tmp_path / "bills_admin.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{path}")
    monkeypatch.setattr(app_database, "engine", engine)
    monkeypatch.setattr(app_database, "AsyncSessionLocal", async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False))
    from main import app

    with TestClient(app) as client:
        s = Shop(client, f"sqlite:///{path}")
        admin = s.add_user(ADMIN_PHONE, ADMIN_PIN, "admin", "KATE")
        s.add(
            BusinessProfile(
                admin_user_id=admin.id,
                business_name="DITTO DIGITAL PRINTSHOP",
                business_address="SAMPLE ADDRESS",
                created_at=clock.now(),
                updated_at=clock.now(),
            )
        )
        s.sign_in(ADMIN_PHONE, ADMIN_PIN)
        yield s
