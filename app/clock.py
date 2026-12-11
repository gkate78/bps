"""
The app's clock. Model defaults take "now" from here, looked up when a row is made (not a reference to
datetime.now kept from when the class was defined), so a test can fix the time for everything (BPS-319).

now() is the shop's local time; utcnow() is UTC (some older columns, BPS-292 will settle on one rule).
"""
from datetime import date, datetime


def now() -> datetime:
    return datetime.now()


def utcnow() -> datetime:
    return datetime.utcnow()


def today() -> date:
    return date.today()
