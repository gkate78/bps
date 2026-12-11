"""
Text that's kept in uppercase and trimmed (the BPS convention), made so whenever a row is saved.

The forms already send most of it in uppercase; this makes sure every way of saving does (imports, scripts, the API).
It replaces the passes that used to rewrite these columns on every start of the app (DEC-110); migration 0006 ran
them once for older databases.
"""
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.models.bill_record import BillRecord
from app.models.business_profile import BusinessProfile
from app.models.user_account import UserAccount

UPPERCASE_FIELDS = {
    UserAccount: ("first_name", "last_name"),
    BusinessProfile: ("business_name", "business_address", "business_phone", "business_email", "tin_number", "receipt_footer"),
    BillRecord: ("account", "biller", "customer_name", "cp_number", "notes", "reference"),
}


def uppercase_text(value):
    return value.strip().upper() if isinstance(value, str) else value


@event.listens_for(Session, "before_flush")
def _uppercase(session: Session, flush_context, instances) -> None:
    for obj in (*session.new, *session.dirty):
        for name in UPPERCASE_FIELDS.get(type(obj), ()):
            value = getattr(obj, name, None)
            fixed = uppercase_text(value)
            if fixed != value:
                setattr(obj, name, fixed)
