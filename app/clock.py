"""
The app's clock: the one place the time is read (BPS-292, DEC-112).

Every timestamp is stored as the shop's local time, without a zone, and the shop's zone is set here
(BPS_TIMEZONE, default Asia/Manila, which has had no daylight saving since 1978). It does not depend on the
zone of the PC or server, so a server running on UTC (the Docker image) still cuts days on Philippine time
and a payment at 00:30 lands on that day's End of day. Before 12-11 some columns were UTC; migration 0008
moved them to local time.

Model defaults take "now" from here, looked up when a row is made, so a test can fix the time for
everything (BPS-319).
"""
import os
from datetime import date, datetime
from zoneinfo import ZoneInfo

SHOP_TIMEZONE = ZoneInfo(os.environ.get("BPS_TIMEZONE", "Asia/Manila"))


def now() -> datetime:
    """The shop's local time, without a zone (as every timestamp is stored)."""
    return datetime.now(SHOP_TIMEZONE).replace(tzinfo=None)


def today() -> date:
    """The shop's date: the day a sale, a payment or an End of day belongs to."""
    return now().date()
